// Retrospective pricing oracle only. Source tags recover an optimal cash path.
#include <map>
#include <algorithm>
#include <cstdint>
using namespace std;
using Q=int64_t;
struct Book {
    map<pair<double,int>,Q> slopes;
    Q* chosen;
    explicit Book(Q* p):chosen(p) {}
    void put(double k,int source,Q qty) {
        if(qty) slopes.emplace(make_pair(k,source),qty);
    }
    void pop(Q qty,bool low) {
        while(qty>0){
            auto it=low?slopes.begin():prev(slopes.end());
            Q f=min(qty,it->second);
            if(low)chosen[it->first.second]+=f;
            qty-=f;it->second-=f;
            if(!it->second)slopes.erase(it);
        }
    }
};
extern "C" void price_path(int n,double incoming,const double* l,const Q* caps,const Q* sides,Q* result){
    // At the lowest incoming holding -caps[0], buying each unit back costs incoming.
    fill(result,result+2*n+1,0);
    Book book(result);
    Q down=caps[0],up=down;
    book.put(incoming,0,2*down);
    for(int i=0;i<n;i++){
        // Default action sells all. One marginal unit either undoes one sale or buys one.
        book.put(l[2*i],2*i+1,sides[2*i]);
        book.put(l[2*i+1],2*i+2,sides[2*i+1]);
        down+=sides[2*i];up+=sides[2*i+1];
        if(down>caps[i+1]){
            book.pop(down-caps[i+1],true);
            down=caps[i+1];
        }
        if(up>caps[i+1]){
            book.pop(up-caps[i+1],false);
            up=caps[i+1];
        }
    }
    for(const auto& [k,f]:book.slopes){
        if(k.first>=0)break;
        result[k.second]+=f;
    }
    result[0]-=caps[0];
    for(int k=0;k<n;k++)result[1+2*k]=sides[2*k]-result[1+2*k];
}
