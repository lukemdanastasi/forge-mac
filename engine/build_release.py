"""Build the tested Wine 11.0 runtime from approved local inputs on Apple silicon."""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile

from .runtime_inventory import inventory_digest
from .build_wine import LOCAL, NOTICES, digest, fresh, require, toolchain, verify_apple


SOURCE = "crossover-sources-26.3.0.tar.gz"
SUPPORT = "Libraries-4.7.3.tar.gz"
MONO = "wine-mono-10.4.1-x86.tar.xz"
ARCHIVES = {
    SOURCE: "ac99c8ca4b3848f3e81784135f023df266b61c2345726ea55a50b3e030dd6872",
    SUPPORT: "a4b5d63493f80698cce5cad8e7212d9a51c8292037b00c478f4652636fcfd331",
    MONO: "a16606ef0724202e6a6848ece6e0cbba64d11e2f11aefe744af1d93c6d9f99bb",
}
# arm64_golden_gate Homebrew bottles, including the package revision in each path.
PACKAGES = {
    "isl/0.28.1": "70fd853b184e13b5d0aba7906d7ec595ddc8edb5e01bde116f5045cd942d61ab",
    "mpfr/4.2.2": "9275968023b1def4b1e0ff2a19e86f053a01bf383570945c9d36218c4c17493a",
    "libmpc/1.4.1": "49301161f91eb2cea57695a69c8060d6a6c41fa97e98643bf3ef6507f97a5bbd",
    "mingw-w64/14.0.0_3": "de39e7069ae35357ab142a1b004c2e4060100ab50d25d9ed500f0ab24b87ee8f",
}
LIBS = set((
    "libMoltenVK libbrotlicommon.1 libbrotlidec.1 libbz2.1 libffi.7 libfreetype.6 "
    "libgmp.10 libgnutls.30 libhogweed.6 libiconv.2 libidn2.0 libintl.8 libnettle.8 "
    "libp11-kit.0 libpng16.16 libtasn1.6 libunistring.5 libz"
).split())
LIBRARIES = frozenset(name + ".dylib" for name in LIBS)
LINK_FLAGS = ("UNIXLDFLAGS=-dynamiclib -install_name @rpath/$(UNIXLIB) "
              "-Wl,-rpath,@loader_path/ -Wl,-rpath,@loader_path/../../")
OVERLAY_DIGEST = "0ffeb20179ce79cd9bf052f877ec73d0317c1aedb07cf1433a87192444978cd5"


def package_name(package):
    return package.split("/")[0] + ".tar.gz"


def verify_overlay(lib):
    require(lib.resolve() == lib and lib.is_dir(), "Expected the mounted evaluation kit.")
    paths = [p.relative_to(lib) for p in lib.rglob("*")]
    require(inventory_digest(lib, paths) == OVERLAY_DIGEST, "Unexpected Apple overlay contents.")
    verify_apple(lib)
    return paths


def verify_archives(downloads, bottles):
    for directory, hashes in ((downloads, ARCHIVES), (bottles, {package_name(p): v for p, v in PACKAGES.items()})):
        for name, expected in hashes.items():
            path = directory / name
            require(path.is_file() and not path.is_symlink() and digest(path) == expected,
                    "Missing input or checksum mismatch for " + name)


def check_member(name):
    rel = Path(name)
    require(not rel.is_absolute() and ".." not in rel.parts, "Unsafe archive path.")
    return rel


def extract_files(archive, destination, selected, *, keep_directories=False):
    """Count regular files only. Mono's layout also includes empty directories."""
    count = 0
    with tarfile.open(archive) as package:
        for member in package:
            rel = check_member(member.name)
            if not selected(rel):
                continue
            dest = destination / rel
            if member.isdir():
                if keep_directories:
                    require(dest.resolve() == dest, "Redirected archive directory.")
                    dest.mkdir(parents=True, exist_ok=True)
                continue
            require(member.isreg(), "Unexpected link or special file in a required component.")
            require(dest.resolve() == dest and not dest.exists(), "Redirected or duplicate archive member.")
            package.extract(member, destination, filter="data")
            count += 1
    return count


def support_file(rel):
    return (rel.is_relative_to("Libraries/Wine/share/wine/gecko")
            or (rel.parent == Path("Libraries/Wine/lib") and rel.name in LIBRARIES))


def prepare_compilers(work, bottles, env):
    # No brew install, no search path changes for Wine. Only toolchain children
    # get access to these host-side dependencies.
    tools = work / "compilers"
    tools.mkdir()
    for package in PACKAGES:
        with tarfile.open(bottles / package_name(package)) as archive:
            for member in archive:
                rel = check_member(member.name)
                require(rel.is_relative_to(package) or (member.isdir() and rel in Path(package).parents),
                        "Unexpected bottle layout.")
                archive.extract(member, tools, filter="data")
    gcc = tools / "mingw-w64/14.0.0_3"
    # Bottling replaces paths inside COFF object debug records as well as
    # headers. Restore the original lengths or the string tables are invalid.
    for entry in gcc.rglob("*"):
        if entry.suffix not in (".h", ".o") or entry.is_symlink() or not entry.is_file():
            continue
        require(entry.resolve() == entry, "Redirected compiler input.")
        data = entry.read_bytes()
        fixed = data.replace(b"@@HOMEBREW_CELLAR@@", b"/opt/homebrew/Cellar")
        fixed = fixed.replace(b"@@HOMEBREW_PREFIX@@", b"/opt/homebrew")
        if fixed != data:
            entry.write_bytes(fixed)
    paths = [str(tools / p / "lib") for p in PACKAGES if not p.startswith("mingw-w64/")]
    paths += ["/opt/homebrew/opt/gmp/lib", "/opt/homebrew/opt/zstd/lib"]
    for tool in (gcc / "bin").iterdir():
        if not tool.name.startswith(("i686-w64-mingw32-", "x86_64-w64-mingw32-")) or not tool.is_file():
            continue
        require(tool.resolve().is_relative_to(gcc), "Redirected cross compiler.")
        wrapper = work / "bin" / tool.name
        with wrapper.open("x") as f:
            f.write("#!/bin/sh\nexport DYLD_LIBRARY_PATH=" + shlex.quote(":".join(paths)) +
                    "\nexec " + shlex.quote(str(tool)) + ' "$@"\n')
        wrapper.chmod(0o700)
    for arch in ("i686", "x86_64"):
        cc = work / "bin" / (arch + "-w64-mingw32-gcc")
        version = subprocess.check_output([cc, "-dumpfullversion"], env=env, text=True).strip()
        require(version == "16.2.0", "Unexpected cross compiler version.")
        output = tools / ("link-check-" + arch + ".exe")
        subprocess.run([cc, "-xc", "-", "-o", output], cwd=tools, env=env, check=True,
                       input=b"#include <windows.h>\nint main(void){return (int)GetLastError();}\n")
        require(output.read_bytes()[:2] == b"MZ", "Cross compiler failed to link a Windows program.")


def compile_wine(work, support, env, jobs, log):
    # Keep the source path in diagnostics and __FILE__ the same as in the
    # playable build. Only the private build tree needs the linker alias.
    output = work / "gcc16/build"
    output.mkdir(parents=True)
    (support / "libfreetype.dylib").symlink_to("libfreetype.6.dylib")
    env = dict(env, CC="/usr/bin/clang -arch x86_64", CXX="/usr/bin/clang++ -arch x86_64",
               CFLAGS="-O2 -Wno-error=implicit-function-declaration", CROSSCFLAGS="-O2",
               LDFLAGS=f"-L{support}", PKG_CONFIG="/usr/bin/false", LD_LIBRARY_PATH="",
               FREETYPE_CFLAGS="-I/opt/homebrew/opt/freetype/include/freetype2",
               GNUTLS_CFLAGS="-I/opt/homebrew/opt/gnutls/include",
               FREETYPE_LIBS=f"-L{support} -lfreetype", GNUTLS_LIBS=f"-L{support} -lgnutls.30",
               ac_cv_lib_soname_freetype="libfreetype.6.dylib", ac_cv_lib_soname_gnutls="libgnutls.30.dylib",
               ac_cv_lib_soname_MoltenVK="libMoltenVK.dylib")

    def run(*args):
        subprocess.run(args, cwd=output, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    print("Configuring Wine 11.0", flush=True)
    disabled = "x wayland oss alsa pulse sane usb v4l2 pcap capi opencl cups gstreamer ffmpeg"
    run("../../sources/wine/configure", "--host=x86_64-apple-darwin24", "--build=x86_64-apple-darwin24",
        "--with-mingw", "--enable-archs=i386,x86_64", "--disable-tests", "--prefix=/opt/forge",
        *("--without-" + k for k in disabled.split()),
        "--with-vulkan", "--with-freetype", "--with-gnutls", "--with-coreaudio")
    lines = (output / "Makefile").read_text().splitlines()
    for name, arch in (("i386", "i686"), ("x86_64", "x86_64")):
        require(f"{name}_CC = {arch}-w64-mingw32-gcc" in lines, "Wine did not select the tested Windows compiler.")
        require(f"{name}_CFLAGS = -O2" in lines, "Unexpected Windows compiler flags.")
    config = set((output / "include/config.h").read_text().splitlines())
    for flag in ('SONAME_LIBGNUTLS "libgnutls.30.dylib"', 'HAVE_GNUTLS_CIPHER_INIT 1',
                 'SONAME_LIBFREETYPE "libfreetype.6.dylib"', 'SONAME_LIBVULKAN "libMoltenVK.dylib"'):
        require("#define " + flag in config, "Missing runtime dependency " + flag)
    # Wine's font generator resolves its x86_64 FreeType beside the tool.
    (output / "tools/sfnt2fon/libfreetype.6.dylib").symlink_to(support / "libfreetype.6.dylib")
    print("Building Windows and macOS modules", flush=True)
    run("make", "-j" + str(jobs), LINK_FLAGS)
    print("Staging into the private build directory", flush=True)
    run("make", "-j" + str(min(4, jobs)), LINK_FLAGS, "DESTDIR=" + str(work / "stage"), "install")
    return work / "stage/opt/forge"


def verify_support(lib):
    """Reject dependencies on an unreviewed sibling or a developer machine."""
    for name in sorted(LIBRARIES):
        path = lib / name
        require(path.is_file() and path.resolve() == path, "Missing support library " + name)
        dependencies = subprocess.check_output(["/usr/bin/otool", "-L", path], text=True).splitlines()[1:]
        require(dependencies, "No load commands in " + name)
        for line in dependencies:
            dep = line.partition(" (compatibility")[0].strip()
            require(dep.startswith(("/usr/lib/", "/System/")) or
                    (Path(dep).parent == Path("@loader_path") and Path(dep).name in LIBRARIES),
                    "Unreviewed dependency in " + name)


def stage(work, installed, support, kit, mono):
    bundle = work / "runtime"
    bundle.mkdir(mode=0o700)
    wine = bundle / "Libraries/Wine"
    shutil.copytree(installed, wine, symlinks=True)
    lib = wine / "lib"
    arch = lib / "wine/x86_64-unix"
    for name in LIBRARIES:
        shutil.copy2(support / name, lib / name)
        require(digest(support / name) == digest(lib / name), "Support library changed.")
    # Sign only our own compilation outputs, before adding the Apple overlay.
    modules = sorted(arch.glob("*.so"))
    require(len(modules) == 28 and (arch / "winecoreaudio.so") in modules
            and (arch / "winemac.so") in modules, "Unexpected native Wine modules.")
    for module in modules:
        commands = subprocess.check_output(["/usr/bin/otool", "-l", module], text=True)
        if "@loader_path/../../ " not in commands:
            subprocess.run(["/usr/bin/install_name_tool", "-add_rpath", "@loader_path/../../", module],
                           check=True)
    for path in [*modules, arch / "wine", wine / "bin/wineserver", wine / "bin/wine"]:
        require(path.is_file() and path.resolve() == path, "Expected local Wine build output.")
        subprocess.run(["/usr/bin/codesign", "-s", "-", "-i", "local.forge.26." + path.name, path], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True)
    for name in NOTICES:
        shutil.copy2(kit / name, bundle / name)
    for name in ("LICENSE", "COPYING.LIB", "AUTHORS", "VERSION"):
        shutil.copy2(work / "sources/wine" / name, bundle / name)
    paths = verify_overlay(kit / "redist/lib")
    subprocess.run(["/usr/bin/ditto", kit / "redist/lib", lib], check=True)
    require(inventory_digest(lib, paths) == OVERLAY_DIGEST, "Apple overlay changed during staging.")
    verify_apple(lib)
    addons = wine / "share/wine"
    shutil.copytree(support.parent / "share/wine/gecko", addons / "gecko")
    count = extract_files(mono, addons / "mono", lambda p: p.is_relative_to("wine-mono-10.4.1"),
                          keep_directories=True)
    require(count == 2921, "Incomplete Mono package.")
    for rel in ("x86_64-unix/wine", "x86_64-unix/ntdll.so", "x86_64-windows/kernelbase.dll",
                "x86_64-windows/ntdll.dll", "i386-windows/kernelbase.dll"):
        print(rel, digest(arch.parent / rel), flush=True)
    return bundle


def build(args):
    work, target = fresh(args.name, LOCAL)
    require(hasattr(tarfile, "data_filter"), "Use Python 3.12 or newer with filtered archive extraction.")
    require(not any(c.isspace() or c in ":$#\\" for c in str(work)),
            "Wine's build paths must be usable in make and compiler flags.")
    downloads = LOCAL / "downloads"
    bottles = LOCAL / "research/min-gcc/downloads"
    kit = args.kit.resolve(strict=True)
    verify_archives(downloads, bottles)
    for name in NOTICES:
        file = kit / name
        require(file.is_file() and not file.is_symlink() and file.stat().st_size, "Missing Apple notice.")
    verify_overlay(kit / "redist/lib")
    for rel in ("gmp/lib/libgmp.10.dylib", "zstd/lib/libzstd.1.dylib",
                "gnutls/include/gnutls/gnutls.h", "freetype/include/freetype2/ft2build.h"):
        require((Path("/opt/homebrew/opt") / rel).is_file(), "Missing Homebrew prerequisite " + rel)
    bison = args.bison.resolve(strict=True)
    print("Verified seven local archives, Homebrew prerequisites and Apple graphics libraries.", flush=True)
    if not args.build:
        print("Dry run. Add --build to prepare compilers and build a new local runtime.")
        return
    work.mkdir(mode=0o700, parents=True)
    env = toolchain(work, bison)
    print("Preparing isolated cross compilers and checking 32-bit and 64-bit links", flush=True)
    prepare_compilers(work, bottles, env)
    count = extract_files(downloads / SOURCE, work, lambda path: path.is_relative_to("sources/wine"))
    require(count == 11086 and (work / "sources/wine/VERSION").read_text().strip() == "Wine version 11.0",
            "Unexpected Wine source tree.")
    count = extract_files(downloads / SUPPORT, work / "support", support_file)
    require(count == len(LIBRARIES) + 60, "Unexpected support library or Gecko layout.")
    support = work / "support/Libraries/Wine/lib"
    verify_support(support)
    with (work / "build.log").open("xb") as log:
        installed = compile_wine(work, support, env, args.jobs, log)
    staged = stage(work, installed, support, kit, downloads / MONO)
    require(not os.path.lexists(target), "Build destination is in use.")
    staged.rename(target)
    print("Staged under .local/" + target.name + ". Use the loader in Libraries/Wine/lib/wine/x86_64-unix.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="unused build name inside .local")
    parser.add_argument("--kit", type=Path, required=True, help="mounted Apple evaluation environment")
    parser.add_argument("--bison", type=Path, default=LOCAL / "research/build-tools/bin/bison")
    parser.add_argument("--jobs", type=int, choices=range(1, 19), default=10)
    parser.add_argument("--build", action="store_true", help="compile after checking inputs")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        print("Build stopped.", error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
