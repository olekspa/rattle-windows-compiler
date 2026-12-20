#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>

// Six bounds used by Rattle's inputs intrinsic. Both pointer lists have a
// trailing null. The UTF-8 strings include their own terminating zero.
struct Bounds {
    char *args, *env, *end;
    char **argv, **envp, **limit;
};
static_assert(sizeof(Bounds)==48);

static bool fill(Bounds* b, wchar_t** argv, int argc, const wchar_t* env) {
    SIZE_T count=SIZE_T(argc)+2, bytes=0;
    for (auto p=env; *p; p+=lstrlenW(p)+1) ++count;
    for (int pass=0;pass<2;++pass) {
        auto slot=b->argv;
        auto next=b->args;
        auto append=[&](const wchar_t* s) {
            int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s,-1,nullptr,0,nullptr,nullptr);
            if(n<=0)return false;
            if(!pass) { bytes+=n; return true; }
            if(WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s,-1,next,n,nullptr,nullptr)!=n)return false;
            *slot++=next;
            next+=n;
            return true;
        };
        for(int i=0;i<argc;++i)if(!append(argv[i]))return false;
        if(pass) { b->env=next; b->envp=++slot; }
        for(auto p=env;*p;p+=lstrlenW(p)+1)if(!append(p))return false;
        if(!pass) {
            b->argv=static_cast<char**>(VirtualAlloc(nullptr,count*sizeof(char*)+bytes,
                MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE));
            if(!b->argv)return false;
            b->args=reinterpret_cast<char*>(b->argv+count);
        } else {
            b->limit=++slot;
            b->end=next;
        }
    }
    DWORD old;
    return VirtualProtect(b->argv,count*sizeof(char*)+bytes,PAGE_READONLY,&old)!=0;
}

extern "C" int rt_init_inputs(Bounds* bounds) {
    int argc=0;
    auto argv=CommandLineToArgvW(GetCommandLineW(),&argc);
    auto env=GetEnvironmentStringsW();
    Bounds b{};
    bool ok=argv && env && fill(&b,argv,argc,env);
    if(argv)LocalFree(argv);
    if(env)FreeEnvironmentStringsW(env);
    if(ok)*bounds=b;
    else if(b.argv)VirtualFree(b.argv,0,MEM_RELEASE);
    return ok;
}

// The emitter reserves a dedicated page for static 2001. It never shares a
// protection boundary with instructions. Publish only read-only bounds.
extern "C" int rt_prepare_inputs(Bounds* page) {
    DWORD old;
    if((reinterpret_cast<ULONG_PTR>(page)&4095) ||
       !VirtualProtect(page,4096,PAGE_READWRITE,&old))return 0;
    int ok=rt_init_inputs(page);
    return VirtualProtect(page,4096,PAGE_READONLY,&old) && ok;
}

extern "C" int rt_prepare_pages(unsigned char* entry,const DWORD* ranges) {
    for(;ranges[0];ranges+=2) {
        DWORD old;
        if(!VirtualProtect(entry+ranges[0],ranges[1],PAGE_READWRITE,&old))return 0;
    }
    return 1;
}
