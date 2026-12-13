#include "api.hpp"
#include <atomic>
#include <iostream>
int main(){
    std::atomic_bool done=false;
    return serve([&](Command c){
        std::cout<<int(c.op)<<' '<<c.id<<' '<<c.state<<' '<<c.value<<std::endl;
        if(c.op==Op::Stop) done=true;
        // Contract test only. No simulated successful audio calls.
        return Result{false,0};
    },[&]{return done.load();})?0:1;
}
