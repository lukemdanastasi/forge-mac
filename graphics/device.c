// Standalone Windows x64 smoke test. Win64 uses one calling convention.
// Layouts from Microsoft's d3d12.h. No SDK, CRT, or game files required.
typedef struct {
    unsigned int a;
    unsigned short b, c;
    unsigned char d[8];
} Guid;

typedef struct {
    unsigned type, count, nodeMask;
} QueryHeapDesc;

typedef struct {
    void *query, *addRef;
    unsigned (*release)(void *);
} UnknownMethods;

typedef struct {
    void *query, *addRef;
    unsigned (*release)(void *);
    void *objectMethods[4];
    void *nodeCount, *queue, *allocator, *graphicsPipeline, *computePipeline, *list;
    int (*checkFeatureSupport)(void *, int, void *, unsigned);
    void *descriptorHeapThroughCopyableFootprints[25];
    int (*createQueryHeap)(void *, const QueryHeapDesc *, const Guid *, void **);
} DeviceMethods;
_Static_assert(__builtin_offsetof(DeviceMethods, createQueryHeap) == 39 * sizeof(void *), "Win64 method layout");

typedef struct {
    unsigned count;
    const unsigned *requested;
    unsigned maximum;
} FeatureLevels;

__declspec(dllimport) int D3D12CreateDevice(void *, int, const Guid *, void **);
__declspec(dllimport) void *GetStdHandle(unsigned);
__declspec(dllimport) int WriteFile(void *, const void *, unsigned, unsigned *, void *);
__declspec(dllimport) __declspec(noreturn) void ExitProcess(unsigned);

static void report(char *line, unsigned number) {
    for (int i = 0; i < 8; ++i)
        line[15 - i] = "0123456789ABCDEF"[(number >> (4 * i)) & 15];
    unsigned written;
    WriteFile(GetStdHandle((unsigned)-11), line, 17, &written, 0);
}

// Probe each type independently. The game log reports no descriptor or count.
static void queryHeaps(void *object, const DeviceMethods *api, unsigned count) {
    static const Guid iid = {0x0d9658ae, 0xed45, 0x469e,
                             {0xa6, 0x1d, 0x97, 0x0e, 0xc5, 0x83, 0xca, 0xb4}};
    static const char labels[][6] = {"OCCLU", "STAMP", "STATS", "STRMO", "COPYT"};
    static const unsigned types[] = {0, 1, 2, 3, 5};
    report((char[]){"COUNT 0x00000000\n"}, count);
    for (unsigned i = 0; i < sizeof types / sizeof types[0]; ++i) {
        QueryHeapDesc desc = {types[i], count, 0};
        void *heap = 0;
        int result = api->createQueryHeap(object, &desc, &iid, &heap);
        char line[] = "----- 0x00000000\n";
        for (unsigned j = 0; j < 5; ++j) line[j] = labels[i][j];
        if (result >= 0 && !heap) result = (int)0x8000ffff; // E_UNEXPECTED
        report(line, result);
        if (heap) (*(const UnknownMethods **)heap)->release(heap);
    }
}

static int probe(void) {
    static const Guid device = {0x189819f1, 0x1db6, 0x4b57,
                                {0xbe, 0x54, 0x18, 0x21, 0x33, 0x9b, 0x85, 0xf7}};
    // Default adapter, D3D_FEATURE_LEVEL_11_0.
    void *object = 0;
    int result = D3D12CreateDevice(0, 0xb000, &device, &object);
    report((char[]){"D3D12 0x00000000\n"}, result);
    if (result < 0 || !object) return 12;

    const DeviceMethods *api = *(const DeviceMethods **)object;
    static const unsigned levels[] = {0xc200, 0xc100, 0xc000, 0xb100, 0xb000};
    FeatureLevels feature = {5, levels, 0};
    // D3D12_FEATURE_FEATURE_LEVELS and D3D12_FEATURE_SHADER_MODEL.
    if (api->checkFeatureSupport(object, 2, &feature, sizeof feature) >= 0)
        report((char[]){"LEVEL 0x00000000\n"}, feature.maximum);
    for (unsigned shader = 0x68; shader >= 0x60; --shader) {
        unsigned model = shader;
        if (api->checkFeatureSupport(object, 7, &model, sizeof model) >= 0) {
            report((char[]){"MODEL 0x00000000\n"}, model);
            break;
        }
    }
    queryHeaps(object, api, 16);
    queryHeaps(object, api, 8192);
    api->release(object);
    return 0;
}

void mainCRTStartup(void) {
    // Without a CRT, returning from the entry thread can leave driver workers alive.
    ExitProcess((unsigned)probe());
}
