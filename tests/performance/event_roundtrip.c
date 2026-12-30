// Standalone Win64 fixture. Each worker has one start event and one reply.
// The measured thread alone takes timestamps. No graphics or game interaction.
typedef unsigned U32;
typedef unsigned long long U64;
typedef void *Handle;
#define API __declspec(dllimport)
API Handle CreateEventA(void *, int, int, const char *);
API int SetEvent(Handle);
API U32 WaitForSingleObject(Handle, U32);
API Handle CreateThread(void *, U64, U32 (*)(void *), void *, U32, U32 *);
API int GetExitCodeThread(Handle, U32 *);
API int CloseHandle(Handle);
API int QueryPerformanceCounter(U64 *);
API int QueryPerformanceFrequency(U64 *);
API Handle GetStdHandle(U32);
API int WriteFile(Handle, const void *, U32, U32 *, void *);
API U32 GetEnvironmentVariableA(const char *, char *, U32);
API __declspec(noreturn) void ExitProcess(U32);

enum { COUNT = 4096, WARMUP = 256, LIMIT_MS = 10000, CASES = 3 };
typedef struct { Handle start, done, thread; } Worker;
static Worker team[8];
static U64 ticks[CASES][COUNT];
static char report[CASES * (COUNT + 3) * 22];
static U32 used;

static U32 reply(void *context) {
    Worker *worker = context;
    for (U32 i = 0; i < COUNT + WARMUP; ++i) {
        if (WaitForSingleObject(worker->start, LIMIT_MS) != 0) return 1;
        if (!SetEvent(worker->done)) return 2;
    }
    return 0;
}

static void exercise(U32 workers, U64 *samples) {
    for (U32 i = 0; i < workers; ++i) {
        team[i].start = CreateEventA(0, 0, 0, 0);
        team[i].done = CreateEventA(0, 0, 0, 0);
        if (!team[i].start || !team[i].done) ExitProcess(11);
        team[i].thread = CreateThread(0, 0, reply, &team[i], 0, 0);
        if (!team[i].thread) ExitProcess(12);
    }
    for (U32 i = 0; i < COUNT + WARMUP; ++i) {
        U64 begin, end;
        if (!QueryPerformanceCounter(&begin)) ExitProcess(13);
        for (U32 j = 0; j < workers; ++j)
            if (!SetEvent(team[j].start)) ExitProcess(14);
        // Separate waits avoid a different wait-all implementation.
        for (U32 j = 0; j < workers; ++j)
            if (WaitForSingleObject(team[j].done, LIMIT_MS) != 0) ExitProcess(15);
        if (!QueryPerformanceCounter(&end) || end <= begin) ExitProcess(16);
        if (i >= WARMUP) samples[i - WARMUP] = end - begin;
    }
    for (U32 i = 0; i < workers; ++i) {
        U32 status;
        if (WaitForSingleObject(team[i].thread, LIMIT_MS) != 0 ||
            !GetExitCodeThread(team[i].thread, &status) || status != 0) ExitProcess(17);
        if (!CloseHandle(team[i].thread) || !CloseHandle(team[i].start) || !CloseHandle(team[i].done))
            ExitProcess(18);
    }
}

static void number(U64 n, char separator) {
    char digits[20];
    U32 count = 0;
    do { digits[count++] = '0' + n % 10; n /= 10; } while (n);
    while (count) report[used++] = digits[--count];
    report[used++] = separator;
}

void mainCRTStartup(void) {
    U64 frequency;
    char order[4];
    U32 seen = 0;
    if (!QueryPerformanceFrequency(&frequency) || !frequency) ExitProcess(1);
    if (GetEnvironmentVariableA("FORGE_SYNC_ORDER", order, sizeof(order)) != CASES) ExitProcess(2);
    for (U32 i = 0; i < CASES; ++i) {
        U32 n = order[i] - '0';
        if ((n != 1 && n != 4 && n != 8) || (seen & n)) ExitProcess(3);
        seen |= n;
        exercise(n, ticks[i]);
    }
    // Keep all formatting and output outside the measured sections.
    for (U32 i = 0; i < CASES; ++i) {
        number(order[i] - '0', ' ');
        number(frequency, ' ');
        for (U32 j = 0; j < COUNT; ++j) number(ticks[i][j], j + 1 == COUNT ? '\n' : ' ');
    }
    U32 written = 0;
    if (!WriteFile(GetStdHandle((U32)-11), report, used, &written, 0) || written != used)
        ExitProcess(19);
    ExitProcess(0);
}
