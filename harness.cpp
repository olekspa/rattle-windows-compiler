#include <windows.h>
#include <stdint.h>
#include <stdio.h>
extern "C" uint64_t blend(uint64_t,uint64_t);
int main(){
    auto lib=LoadLibraryW(L".\\probe.dll");
    if(!lib)return 2;
    auto fn=reinterpret_cast<decltype(&blend)>(GetProcAddress(lib,"blend"));
    if(!fn)return 3;
    uint64_t a=0,b=UINT64_MAX;
    for(int i=0;i<1000000;i++){
        auto expected=(a^b)*37+a;
        if(blend(a,b)!=expected || fn(a,b)!=expected)return 4;
        a=a*6364136223846793005ULL+1;
        b=(b^(b>>17))*2862933555777941757ULL+3037000493ULL;
    }
    puts("PASS: 1,000,000 input pairs, static COFF and dynamically loaded DLL");
}
