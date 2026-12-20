#include "../windows/runtime/inputs.cpp"
#include <cassert>
#include <cstring>
#include <cstdio>
int main() {
    SetEnvironmentVariableW(L"RATTLE_TEST_UNICODE",L"\u03a9");
    Bounds b{};
    assert(rt_init_inputs(&b));
    assert(b.argv[0]==b.args && b.envp==b.argv+5);
    assert(!strcmp(b.argv[1],"two words") && !strcmp(b.argv[2],""));
    assert(!strcmp(b.argv[3],"\xce\xa9"));
    assert(!b.argv[4] && !b.limit[-1] && *b.envp==b.env);
    bool seen=false;
    auto next=b.args;
    for(auto p=b.argv;p!=b.limit;++p) {
        if(!*p)continue;
        assert(next==*p);
        if(!strcmp(*p,"RATTLE_TEST_UNICODE=\xce\xa9"))seen=true;
        next+=strlen(*p)+1;
    }
    assert(seen && next==b.end);
    MEMORY_BASIC_INFORMATION info{};
    assert(VirtualQuery(b.argv,&info,sizeof info) && info.Protect==PAGE_READONLY);
    assert(VirtualFree(b.argv,0,MEM_RELEASE));
    auto page=static_cast<Bounds*>(VirtualAlloc(nullptr,4096,MEM_COMMIT|MEM_RESERVE,PAGE_READONLY));
    assert(page && rt_prepare_inputs(page));
    assert(VirtualQuery(page,&info,sizeof info) && info.Protect==PAGE_READONLY);
    assert(!strcmp(page->argv[1],"two words"));
    assert(VirtualFree(page->argv,0,MEM_RELEASE));
    assert(VirtualFree(page,0,MEM_RELEASE));
    puts("Rattle input bounds passed");
}
