# Preserve source file names and line numbers for Play Console deobfuscated crash traces
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile

# Keep Room / WorkManager databases & App Startup initializers under R8 full mode (AGP 9+)
-keep class * extends androidx.room.RoomDatabase { *; }
-keep class androidx.work.impl.WorkDatabase_Impl { *; }
-keep class * implements androidx.startup.Initializer { <init>(); }

# Keep WorkManager workers instantiated via reflection
-keep class * extends androidx.work.ListenableWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
-keep class com.jiwon.macdmonitor.monitor.SignalCheckWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
-keep class com.jiwon.macdmonitor.monitor.AlignmentCheckReceiver { *; }
-keep class com.jiwon.macdmonitor.monitor.BootReceiver { *; }

# Keep enum names serialized in SharedPreferences
-keepclassmembers enum com.jiwon.macdmonitor.engine.** {
    public static **[] values();
    public static ** valueOf(java.lang.String);
}
