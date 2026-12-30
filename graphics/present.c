// Small Windows x64 D3D12 / DXGI presentation fixture. No game or client.
typedef unsigned U32;
typedef unsigned long long U64;
typedef struct { U32 a; unsigned short b, c; unsigned char d[8]; } Guid;
typedef struct { U32 width, height, format, stereo, samples, quality, usage,
                      buffers, scaling, effect, alpha, flags; } SwapDesc;
typedef struct { U32 type, flags; void *resource; U32 subresource, before, after; } Transition;
typedef struct { void *hwnd; U32 msg; U64 wparam, lparam; U32 time, x, y, reserved; } Message;
typedef struct { U64 budget, usage, available, reserved; } VideoMemoryInfo;
_Static_assert(sizeof(SwapDesc) == 48 && sizeof(Transition) == 32 && sizeof(Message) == 48, "Win64 ABI");

// Only the public COM slots used here. All methods use the Win64 calling convention.
#define METHOD(obj, slot, ret, ...) ((ret (*)(void *, ##__VA_ARGS__))(*(void ***)(obj))[slot])
static void release(void *obj) { if (obj) METHOD(obj, 2, U32)(obj); }
#define API __declspec(dllimport)
API int D3D12CreateDevice(void *, int, const Guid *, void **);
API int CreateDXGIFactory1(const Guid *, void **);
API void *CreateWindowExA(U32, const char *, const char *, U32, int, int, int, int,
                          void *, void *, void *, void *);
API int DestroyWindow(void *);
API int PeekMessageA(Message *, void *, U32, U32, U32);
API U64 DispatchMessageA(const Message *);
API void *GetStdHandle(U32);
API U32 GetEnvironmentVariableA(const char *, char *, U32);
API int WriteFile(void *, const void *, U32, U32 *, void *);
API void *CreateEventA(void *, int, int, const char *);
API int CloseHandle(void *);
API U32 WaitForSingleObject(void *, U32);
API U32 MsgWaitForMultipleObjectsEx(U32, void *const *, U32, U32, U32);
API void *CreateThread(void *, U64, U32 (*)(void *), void *, U32, U32 *);
API int GetExitCodeThread(void *, U32 *);
API U64 GetTickCount64(void);
API void *ConvertThreadToFiber(void *);
API int ConvertFiberToThread(void);
API void *CreateFiber(U64, void (*)(void *), void *);
API void SwitchToFiber(void *);
API void DeleteFiber(void *);
API __declspec(noreturn) void ExitProcess(U32);
// Win64 GetCurrentFiber(), as in winnt.h. Only compare our own fiber handles.
U64 __readgsqword(unsigned long);
#pragma intrinsic(__readgsqword)
static void *current_fiber(void) { return (void *)__readgsqword(0x20); }
int _fltused;

static const Guid deviceID = {0x189819f1,0x1db6,0x4b57,{0xbe,0x54,0x18,0x21,0x33,0x9b,0x85,0xf7}};
static const Guid queueID = {0x0ec870a6,0x5d7e,0x4c22,{0x8c,0xfc,0x5b,0xaa,0xe0,0x76,0x16,0xed}};
static const Guid factoryID = {0x50c83a1c,0xe072,0x4c48,{0x87,0xb0,0x36,0x30,0xfa,0x36,0xa6,0xd0}};
static const Guid factory4ID = {0x1bc6ea02,0xef36,0x464f,{0xbf,0x0c,0x21,0xca,0x39,0xe5,0x16,0x8a}};
static const Guid adapter3ID = {0x645967a4,0x1392,0x4310,{0xa7,0x98,0x80,0x53,0xce,0x3e,0x93,0xfd}};
static const Guid swapID = {0x94d99bdb,0xf1f8,0x4ab0,{0xb2,0x36,0x7d,0xa0,0x17,0x0e,0xda,0xb1}};
static const Guid resourceID = {0x696442be,0xa72e,0x4059,{0xbc,0x79,0x5b,0x5c,0x98,0x04,0x0f,0xad}};
static const Guid heapID = {0x8efb471d,0x616c,0x4f49,{0x90,0xf7,0x12,0x7b,0xb7,0x63,0xfa,0x51}};
static const Guid allocatorID = {0x6102dee4,0xaf59,0x4b09,{0xb9,0x99,0xb4,0x4d,0x73,0xf0,0x9b,0x24}};
static const Guid listID = {0x5b160d0f,0xac1b,0x4185,{0x8b,0xa8,0xb3,0xae,0x42,0xa5,0xa4,0x55}};
static const Guid fenceID = {0x0a753dcf,0xc4d8,0x4b91,{0xad,0xf6,0xbe,0x5a,0x60,0xd9,0x5a,0x76}};

static void report(const char *name, U32 result) {
    char line[] = "----- 0x00000000\n";
    for (int i = 0; i < 5; ++i) line[i] = name[i];
    for (int i = 0; i < 8; ++i) line[15-i] = "0123456789ABCDEF"[(result >> (4*i)) & 15];
    U32 written;
    WriteFile(GetStdHandle((U32)-11), line, sizeof line - 1, &written, 0);
}

#define CHECK(label, call) do { int hr = (call); if (hr != 0) { report(label, hr); goto finish; } } while (0)
#define CREATE(label, slot, arg, iid, result) \
    CHECK(label, METHOD(device,slot,int,const U32 *,const Guid *,void **)(device,arg,&iid,&result))

enum { WORKER=1, FIBER=2 };
typedef struct {
    void *window, *caller, *renderer;
    U32 mode, status, done;
} Run;

static int pump_messages(void) {
    Message msg;
    while (PeekMessageA(&msg,0,0,0,1)) {
        if (msg.msg==0x10 || msg.msg==0x12) return 0;
        DispatchMessageA(&msg);
    }
    return 1;
}

static int present(Run *run) {
    void *device=0, *factory=0, *queue=0, *swap1=0, *swap=0, *heap=0, *fence=0;
    void *factory4=0, *adapter3=0;
    void *allocator=0, *list=0, *buffers[2]={0,0};
    int status=1;
    void *event=CreateEventA(0,0,0,0);
    if (!event) { report("WIN32",1); goto finish; }
    CHECK("D3D12",D3D12CreateDevice(0,0xb000,&deviceID,&device));
    CHECK("FACTY",CreateDXGIFactory1(&factoryID,&factory));
    static const U32 directQueue[4]={0,0,0,0}, rtvHeap[4]={2,2,0,0};
    CREATE("QUEUE",8,directQueue,queueID,queue);
    // RGBA8, render target output, 2 buffers, flip discard.
    SwapDesc desc={640,360,28,0,1,0,32,2,0,4,0,0};
    char large[2];
    if (GetEnvironmentVariableA("FORGE_PRESENT_1440P",large,sizeof large)==1 && large[0]=='1') {
        desc.width=2560;
        desc.height=1440;
    }
    CHECK("CHAIN",METHOD(factory,15,int,void *,void *,const SwapDesc *,void *,void *,void **)
          (factory,queue,run->window,&desc,0,0,&swap1));
    CHECK("SWAP3",METHOD(swap1,0,int,const Guid *,void **)(swap1,&swapID,&swap));
    SwapDesc actual;
    CHECK("SIZED",METHOD(swap1,18,int,SwapDesc *)(swap1,&actual)); // GetDesc1
    if (actual.width!=desc.width || actual.height!=desc.height) {
        report("SIZED",actual.width);
        goto finish;
    }
    report("WIDTH",actual.width);
    report("CHAIN",0);
    char query[2];
    if (GetEnvironmentVariableA("FORGE_QUERY_MEMORY",query,sizeof query)==1 && query[0]=='1') {
        // Match this device to its own adapter, even with multiple GPUs. The
        // Win64 COM method returns the LUID struct through a hidden pointer.
        U64 luid=0;
        METHOD(device,43,U64 *,U64 *)(device,&luid); // GetAdapterLuid
        CHECK("FACT4",METHOD(factory,0,int,const Guid *,void **)(factory,&factory4ID,&factory4));
        CHECK("ADPT3",METHOD(factory4,26,int,U64,const Guid *,void **)(factory4,luid,&adapter3ID,&adapter3));
        U32 budgets=0;
        for (U32 group=0;group<2;group++) {
            VideoMemoryInfo info={0};
            // IDXGIAdapter3::QueryVideoMemoryInfo, node 0, local then non-local.
            int hr=METHOD(adapter3,14,int,U32,U32,VideoMemoryInfo *)(adapter3,0,group,&info);
            report(group ? "NONLC" : "LOCAL",hr);
            if (hr) goto finish;
            if (info.budget) budgets|=1u<<group;
        }
        report("BDGET",budgets);
    }
    CREATE("HEAPS",14,rtvHeap,heapID,heap);
    U64 start=0;
    METHOD(heap,9,U64 *,U64 *)(heap,&start); // GetCPUDescriptorHandleForHeapStart
    U32 stride=METHOD(device,15,U32,U32)(device,2);
    for (U32 i=0;i<2;i++) {
        CHECK("BUFER",METHOD(swap,9,int,U32,const Guid *,void **)(swap,i,&resourceID,&buffers[i]));
        METHOD(device,20,void,void *,void *,U64)(device,buffers[i],0,start+i*stride);
    }
    CHECK("FENCE",METHOD(device,36,int,U64,U32,const Guid *,void **)(device,0,0,&fenceID,&fence));
    CHECK("ALLOC",METHOD(device,9,int,U32,const Guid *,void **)(device,0,&allocatorID,&allocator));
    CHECK("CLIST",METHOD(device,12,int,U32,U32,void *,void *,const Guid *,void **)
          (device,0,0,allocator,0,&listID,&list));
    for (U32 frame=0;frame<720;frame++) {
        if (!pump_messages()) {report("CLOSE",frame);goto finish;}
        if (frame) {
            CHECK("RESET",METHOD(allocator,8,int)(allocator));
            CHECK("RESET",METHOD(list,10,int,void *,void *)(list,allocator,0));
        }
        U32 i=METHOD(swap,36,U32)(swap); // GetCurrentBackBufferIndex
        if (i>1) {report("INDEX",i);goto finish;}
        Transition t={0,0,buffers[i],0xffffffff,0,4}; // PRESENT to RENDER_TARGET
        METHOD(list,26,void,U32,const Transition *)(list,1,&t);
        float phase=(float)(frame<360 ? frame : 720-frame)/360.0f;
        const float color[4]={0.09f+0.12f*phase,0.18f,0.27f-0.07f*phase,1};
        METHOD(list,48,void,U64,const float *,U32,void *)(list,start+i*stride,color,0,0);
        t.before=4; t.after=0;
        METHOD(list,26,void,U32,const Transition *)(list,1,&t);
        CHECK("CLOSE",METHOD(list,9,int)(list));
        METHOD(queue,10,void,U32,void **)(queue,1,&list);
        int result=METHOD(swap,8,int,U32,U32)(swap,1,0);
        CHECK("SIGNA",METHOD(queue,14,int,void *,U64)(queue,fence,frame+1));
        CHECK("EVENT",METHOD(fence,9,int,U64,void *)(fence,frame+1,event));
        CHECK("WAITF",WaitForSingleObject(event,5000));
        CHECK("PRESN",result);
        if (!frame) report("FIRST",0);
        if (run->mode & FIBER) {
            if (current_fiber()!=run->renderer) { report("FIBER",3); goto finish; }
            SwitchToFiber(run->caller);
            if (current_fiber()!=run->renderer) { report("FIBER",4); goto finish; }
        }
    }
    report("COUNT",720);
    status=0;
finish:
    release(list); release(allocator); release(fence);
    release(buffers[0]); release(buffers[1]); release(heap);
    release(adapter3); release(factory4);
    release(swap); release(swap1); release(queue); release(factory); release(device);
    if (event) CloseHandle(event);
    return status;
}

static void render_fiber(void *context) {
    Run *run=context;
    if (current_fiber()!=run->renderer) report("FIBER",2);
    else run->status=present(run);
    run->done=1;
    // A returning fiber would exit the whole thread.
    SwitchToFiber(run->caller);
    ExitProcess(2);
}

static U32 render_thread(void *context) {
    Run *run=context;
    if (!(run->mode & FIBER)) return present(run);
    run->caller=ConvertThreadToFiber(0);
    if (!run->caller) { report("FIBER",1); return 1; }
    if (current_fiber()!=run->caller) { report("FIBER",8); return 1; }
    run->renderer=CreateFiber(0,render_fiber,run);
    if (!run->renderer) { report("FIBER",5); return 1; }
    do {
        SwitchToFiber(run->renderer);
        if (current_fiber()!=run->caller) { report("FIBER",6); return 1; }
    } while (!run->done);
    DeleteFiber(run->renderer);
    if (!ConvertFiberToThread()) { report("FIBER",7); return 1; }
    return run->status;
}

static U32 render_worker(Run *run) {
    void *worker=CreateThread(0,0,render_thread,run,0,0);
    if (!worker) { report("THRED",1); return 1; }
    // DXGI can synchronously message the window owner during creation and Present.
    // A blocking join without a message pump would deadlock the fixture itself.
    U64 started=GetTickCount64();
    for (;;) {
        U32 wait=MsgWaitForMultipleObjectsEx(1,&worker,100,0x04ff,4); // QS_ALLINPUT, MWMO_INPUTAVAILABLE
        if (!wait) break;
        if (wait==1 && !pump_messages()) { report("CLOSE",1); ExitProcess(1); }
        if ((wait!=1 && wait!=258) || GetTickCount64()-started>60000) {
            report("THRED",wait);
            ExitProcess(1);
        }
    }
    U32 status=1;
    if (!GetExitCodeThread(worker,&status)) { report("THRED",2); status=1; }
    CloseHandle(worker);
    return status;
}

void mainCRTStartup(void) {
    Run run={0,0,0,0,1,0};
    char mode[2];
    U32 length=GetEnvironmentVariableA("FORGE_PRESENT_MODE",mode,sizeof mode);
    if (length) {
        if (length!=1 || mode[0]<'0' || mode[0]>'3') { report("SCHED",4); ExitProcess(1); }
        run.mode=mode[0]-'0';
    }
    // WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST. A covered test
    // window can submit all 720 frames and have every one skipped by Metal.
    run.window=CreateWindowExA(0x08000088,"STATIC","Forge presentation check",0x90000000,
                                80,100,640,360,0,0,0,0);
    if (!run.window) { report("WIN32",2); ExitProcess(1); }
    U32 status=(run.mode & WORKER) ? render_worker(&run) : render_thread(&run);
    if (!DestroyWindow(run.window)) { report("WIN32",3); ExitProcess(1); }
    if (!status) report("SCHED",run.mode);
    ExitProcess(status);
}
