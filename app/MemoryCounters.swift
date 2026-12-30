// Optional, read-only host counters shared by the native app and external sampler.
import Darwin
import Foundation

struct MemoryCounters {
    private static let host = mach_host_self()
    private static let pageSize = UInt64(getpagesize())

    let pressure: UInt32
    let swapUsed: UInt64
    let compressor: UInt64
    let swapins: UInt64
    let swapouts: UInt64
    let compressions: UInt64
    let decompressions: UInt64

    private static func read<T>(_ key: String, _ value: inout T) -> Bool {
        let expected = MemoryLayout<T>.size
        var size = expected
        let code = withUnsafeMutableBytes(of: &value) { bytes in
            sysctlbyname(key, bytes.baseAddress, &size, nil, 0)
        }
        return code == 0 && size == expected
    }

    static func current() -> Self? {
        var info = vm_statistics64_data_t()
        let words = MemoryLayout<vm_statistics64_data_t>.stride / MemoryLayout<integer_t>.stride
        var count = mach_msg_type_number_t(words)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: words) {
                host_statistics64(host, HOST_VM_INFO64, $0, &count)
            }
        }
        var state: UInt32 = 0
        var swap = xsw_usage()
        guard result == KERN_SUCCESS, count == words, pageSize > 0,
              read("kern.memorystatus_vm_pressure_level", &state), [1, 2, 4].contains(state),
              read("vm.swapusage", &swap), swap.xsu_used <= swap.xsu_total else { return nil }
        return MemoryCounters(pressure: state, swapUsed: swap.xsu_used,
                              compressor: UInt64(info.compressor_page_count) * pageSize,
                              swapins: info.swapins, swapouts: info.swapouts,
                              compressions: info.compressions, decompressions: info.decompressions)
    }

    func follows(_ start: Self) -> Bool {
        swapins >= start.swapins && swapouts >= start.swapouts &&
        compressions >= start.compressions && decompressions >= start.decompressions
    }

    // Only emit counters relative to the first reading in this pass. The
    // collector's pipe is private. A failed sample invalidates the memory report.
    func fields(footprint: UInt64, since start: Self) -> String? {
        guard follows(start) else { return nil }
        let numbers = [footprint, UInt64(pressure), swapUsed, compressor, swapins - start.swapins,
                       swapouts - start.swapouts, compressions - start.compressions,
                       decompressions - start.decompressions]
        return numbers.map { String($0) }.joined(separator: " ")
    }
}
