package com.jiwon.macdmonitor.data

import com.jiwon.macdmonitor.engine.Candle
import com.jiwon.macdmonitor.engine.MacdEngine
import com.jiwon.macdmonitor.engine.MacdPoint
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TimeframeSnapshot
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

data class MarketBundle(
    val symbol: String,
    val fetchedAtMs: Long,
    val sourceHost: String,
    val livePrice: Double,
    val snapshots: Map<Timeframe, TimeframeSnapshot>,
    val seriesByTf: Map<Timeframe, List<MacdPoint>>,
    val h4Candles: List<Candle> = emptyList(),
)

class BinanceRepository {
    private val hosts = listOf(
        "https://data-api.binance.vision",
        "https://api.binance.com",
    )

    suspend fun fetchAllTimeframes(
        symbol: String,
        limit: Int = 250,
        h4Limit: Int = 500,
    ): MarketBundle = coroutineScope {
        val cleanSymbol = symbol.trim().uppercase()
        val effectiveH4Limit = h4Limit.coerceIn(limit, 1000)
        val deferreds = Timeframe.entries.map { tf ->
            async(Dispatchers.IO) {
                try {
                    val tfLimit = if (tf == Timeframe.H4) effectiveH4Limit else limit
                    val (candles, host) = fetchKlines(cleanSymbol, tf.binanceInterval, tfLimit)
                    val series = MacdEngine.computeSeries(candles)
                    require(series.size >= 2) { "Insufficient MACD points for $cleanSymbol ${tf.label}" }
                    Triple(tf, Pair(candles, series), host)
                } catch (e: Exception) {
                    if (e is CancellationException || tf != Timeframe.W1) throw e
                    // A short listing history or weekly feed error can leave the weekly span unavailable.
                    null
                }
            }
        }
        val results = deferreds.awaitAll().filterNotNull()
        val seriesByTf = LinkedHashMap<Timeframe, List<MacdPoint>>()
        var h4Candles: List<Candle> = emptyList()
        var hostUsed = hosts.first()
        for ((tf, pair, host) in results) {
            val (candles, series) = pair
            seriesByTf[tf] = series
            if (tf == Timeframe.H4) {
                h4Candles = candles
            }
            hostUsed = host
        }

        // Single causal source of truth: anchor all closed snapshots to the latest completed 5m candle
        val m5Series = seriesByTf[Timeframe.M5] ?: error("Missing 5m series for $cleanSymbol")
        require(m5Series.size >= 2) { "Insufficient 5m MACD points for $cleanSymbol" }
        val latestClosed5m = m5Series[m5Series.size - 2]
        val closedBoundaryMs = latestClosed5m.candle.closeTimeMs + 1L

        val snapshots = LinkedHashMap<Timeframe, TimeframeSnapshot>()
        for (tf in Timeframe.entries) {
            val series = seriesByTf[tf] ?: continue
            val forming = series.last()
            val closed = if (tf == Timeframe.M5) {
                latestClosed5m
            } else {
                val atBoundary = MacdEngine.latestClosedAt(series, closedBoundaryMs)
                atBoundary ?: if (tf == Timeframe.W1) continue else series[series.size - 2]
            }
            snapshots[tf] = TimeframeSnapshot(tf = tf, closed = closed, forming = forming)
        }

        val livePrice = snapshots[Timeframe.M5]?.forming?.candle?.close
            ?: error("Missing 5m price for $cleanSymbol")

        MarketBundle(
            symbol = cleanSymbol,
            fetchedAtMs = System.currentTimeMillis(),
            sourceHost = hostUsed.removePrefix("https://"),
            livePrice = livePrice,
            snapshots = snapshots,
            seriesByTf = seriesByTf,
            h4Candles = h4Candles,
        )
    }

    private suspend fun fetchKlines(symbol: String, interval: String, limit: Int): Pair<List<Candle>, String> =
        withContext(Dispatchers.IO) {
            var lastError: Exception? = null
            for (host in hosts) {
                val endpoint = "$host/api/v3/klines?symbol=$symbol&interval=$interval&limit=$limit"
                try {
                    val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 8000
                        readTimeout = 8000
                        setRequestProperty("User-Agent", "MACD8StateAndroid/1.0")
                    }
                    try {
                        val code = conn.responseCode
                        if (code !in 200..299) {
                            throw IllegalStateException("Binance HTTP $code ($symbol $interval)")
                        }
                        val body = BufferedReader(InputStreamReader(conn.inputStream)).use { it.readText() }
                        val arr = JSONArray(body)
                        val candles = ArrayList<Candle>(arr.length())
                        for (i in 0 until arr.length()) {
                            val row = arr.getJSONArray(i)
                            candles.add(
                                Candle(
                                    openTimeMs = row.getLong(0),
                                    open = row.getString(1).toDouble(),
                                    high = row.getString(2).toDouble(),
                                    low = row.getString(3).toDouble(),
                                    close = row.getString(4).toDouble(),
                                    volume = row.getString(5).toDouble(),
                                    closeTimeMs = row.getLong(6),
                                ),
                            )
                        }
                        return@withContext Pair(candles, host)
                    } finally {
                        conn.disconnect()
                    }
                } catch (e: Exception) {
                    if (e is CancellationException) throw e
                    lastError = e
                }
            }
            throw lastError ?: IllegalStateException("Unable to fetch klines for $symbol $interval")
        }
}
