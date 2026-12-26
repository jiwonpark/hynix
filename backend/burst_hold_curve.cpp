// Compute exact discrete cost slopes in both directions. No price data outside each specified interval.
#include <map>
#include <array>
#include <algorithm>
#include <cstdint>
using I=int64_t;
struct Curve {
  std::map<I,I> level;
  int l=0,h=0,n=0;
  std::array<int,152> stop;
  std::array<I,152> cost;
  void next(I buy,I sell,int x,int y,int lim){
    if(x)level[buy]+=x;
    if(y)level[sell]+=y;
    l-=y;h+=x;
    while(l< -lim){
      auto it=level.begin();int k=std::min<I>(-lim-l,it->second);
      l+=k;it->second-=k;if(!it->second)level.erase(it);
    }
    while(h>lim){
      auto it=std::prev(level.end());int k=std::min<I>(h-lim,it->second);
      h-=k;it->second-=k;if(!it->second)level.erase(it);
    }
  }
  void finish(){
    int a=l;
    for(auto kv:level){a+=kv.second;cost[n]=kv.first;stop[n++]=a;}
  }
  I slope(int q)const{ // F(q) - F(q-1) for l < q <= h
    return cost[std::lower_bound(stop.begin(),stop.begin()+n,q)-stop.begin()];
  }
};
int choose(const Curve& a,const Curve& b,int s){
  int lo=std::max(a.l,s==0?a.l:s==1?b.l:-b.h);
  int hi=std::min(a.h,s==0?a.h:s==1?b.h:-b.l);
  auto g=[&](int i){return a.slope(i)+(s==1?b.slope(i):s==-1?-b.slope(1-i):0);};
  if(hi>0&&g(1)<0){
    int x=1,y=hi+1;
    while(y-x>1){int k=(x+y)/2;if(g(k)<0)x=k;else y=k;}
    return x;
  }
  if(lo<0&&g(0)>0){
    int x=lo,y=0;
    while(y-x>1){int k=x+(y-x)/2;if(g(k)>0)y=k;else x=k;}
    return x;
  }
  return 0;
}
extern "C" int center(int n,int horizon,int lim,const I* prices,const I* qty,const I* ref,I* out){
  if(horizon>72||lim<=0||lim>1000000)return 1;
  for(int j=0;j<n;j++){
    Curve a,b;
    for(int k=0;k<horizon;k++){
      int i=(2*horizon*j+k)*2;
      int r=(2*horizon*(j+1)-1-k)*2;
      if(prices[i]<prices[i+1]||prices[r]<prices[r+1])return 2;
      a.next(prices[i]-ref[j],prices[i+1]-ref[j],qty[i],qty[i+1],lim);
      b.next(ref[j]-prices[r+1],ref[j]-prices[r],qty[r+1],qty[r],lim);
    }
    a.finish();b.finish();
    I* row=out+7*j;
    row[0]=choose(a,b,0);
    row[1]=choose(a,b,1);
    row[2]=choose(a,b,-1);
    row[3]=a.h>0?a.slope(1):0;
    row[4]=a.l<0?a.slope(0):0;
    row[5]=a.h>lim/2?a.slope(1+lim/2):0;
    row[6]=a.l< -lim/2?a.slope(-lim/2):0;
  }
  return 0;
}
extern "C" void trace(int length,const I* path,int n,const I* ends,int32_t* out){
    for(int j=0;j<n;j++){
        I width=ends[j],low=path[0],high=path[0],twice=2*path[0];
        bool ready=false;
        for(int t=0;t<length;t++){
            I v=path[t];
            if(!ready){
                low=std::min(low,v);high=std::max(high,v);
                if(high-low<width)twice=low+high;
                else ready=true;
            }
            if(ready)twice=std::clamp(twice,2*v-width,2*v+width);
            out[t*n+j]=int32_t(2*v-twice);
        }
    }
}
