#include <windows.h>
#include <cassert>
#include <cstring>
#include <cstdio>
#include <thread>
extern "C" void test_wait(volatile LONG*,LONG,bool,unsigned long long);
extern "C" void test_wake(volatile LONG*,unsigned);
extern "C" unsigned char *test_map(size_t);
extern "C" unsigned char *test_remap(unsigned char*,size_t,size_t);
extern "C" void test_unmap(unsigned char*,size_t);
static DWORD state(void* p) {
    MEMORY_BASIC_INFORMATION info{};
    assert(VirtualQuery(p,&info,sizeof info));
    return info.State;
}
int main() {
    auto empty=test_map(0);
    assert(empty && *empty==0);
    test_unmap(empty,0);
    assert(state(empty)==MEM_COMMIT && !test_remap(empty,0,4096));
    test_unmap(empty,1);
    auto p=test_map(4096);
    assert(p && state(p)==MEM_COMMIT);
    for(int i=0;i<4096;i++)assert(p[i]==0);
    memset(p,0x5a,4096);
    assert(!test_remap(p,4096,1));
    assert(!test_remap(p,4096,SIZE_MAX));
    assert(test_remap(p,4096,4096)==p);
    auto q=test_remap(p,4096,16384);
    assert(q && state(p)==MEM_FREE);
    for(int i=0;i<16384;i++)assert(q[i]==(i<4096?0x5a:0));
    test_unmap(q,16384);
    assert(state(q)==MEM_FREE);
    volatile LONG word=0;
    test_wait(&word,1,false,0);
    test_wait(&word,0,true,0);
    test_wait(&word,0,true,1000000);
    for(unsigned count : {1u,2u,~0u}) {
        InterlockedExchange(&word,0);
        std::thread worker([&] {
            Sleep(20);
            InterlockedExchange(&word,1);
            test_wake(&word,count);
        });
        auto before=GetTickCount64();
        while (!InterlockedCompareExchange(&word,0,0))
            test_wait(&word,0,true,3000000000ULL);
        assert(GetTickCount64()-before < 2000);
        worker.join();
    }
    puts("Windows Rattle page and wait ABI passed");
}
