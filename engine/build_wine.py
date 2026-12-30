"""Build the two Wine components used by Forge, using only staged local inputs."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile


ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
REVISION = "aa8cf4ad623fcd7ae7b822bbba7a147bd96b4f27"
REVISION_TIME = 1796110388
ARCHIVE = "edadb16265bd07547b6c470a86d3b1f6b9c7c9f7c046417e2c91dcf97bb0f3ed"
PATCHES = {
    "0003.patch": "52d5c1b13e72e633d473c7babc9ec9644a9c852fe849fdf901bd30cea90ce51f",
    "0007.patch": "da815710a4875f02db29314c39b9c2535a0b009a5e7d5b91dcf3d88cd2322fa0",
}
SOURCES = (
    "VERSION COPYING.LIB LICENSE NOTICES.md configure configure.ac aclocal.m4 "
    "include tools server dlls/kernelbase dlls/ntdll dlls/stdole2.tlb dlls/stdole32.tlb "
    "libs/winecrt0 libs/uuid libs/compiler-rt libs/wpp"
).split()
MODULES = (
    "tools/winebuild tools/winegcc tools/wmc tools/wrc tools/widl include dlls/kernelbase "
    "dlls/ntdll dlls/stdole2.tlb dlls/stdole32.tlb libs/winecrt0 libs/uuid libs/compiler-rt"
)
WINDOWS = Path("x86_64-windows/kernelbase.dll")
NATIVE = Path("x86_64-unix/ntdll.so")
APPLE_FILES = {
    "libd3dshared.dylib": "359b318b6496b158289904fd672f45d975922bf26ab4f0a4ecf90e53d4f873ac",
    "D3DMetal.framework/D3DMetal": "beb7b420cc60d0b1691158e7fc9875821391129d5984e0567268a1bb5de6a083",
}
NOTICES = ("Acknowledgements.rtf", "License.rtf", "Read Me.rtf")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def fresh(name, local):
    require(re.fullmatch(r"[a-z][a-z0-9-]{0,30}", name), "Choose a short lowercase build name.")
    work = local / "builds" / name
    target = local / ("winecx-local-" + name)
    for path in (work, target):
        require(not path.exists() and not path.is_symlink() and path.resolve() == path,
                "Build name is taken or the destination is redirected.")
    return work, target


def verify_apple(lib):
    external = lib / "external"
    for filename, expected in APPLE_FILES.items():
        component = external / filename
        require(component.resolve().is_relative_to(external) and digest(component) == expected,
                "Expected the reviewed Apple 4.0 beta 4 evaluation kit.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "-R=anchor apple",
                        external / filename.split("/")[0]], check=True)


def verify_inputs(archive, inputs, kit):
    require(digest(archive) == ARCHIVE, "WineCX archive checksum mismatch.")
    for patch, expected in PATCHES.items():
        require(digest(inputs / patch) == expected, "WineCX patch checksum mismatch.")
    for name in NOTICES:
        notice = kit / name
        require(notice.is_file() and not notice.is_symlink() and notice.stat().st_size,
                "Missing Apple kit notice.")
    verify_apple(kit / "redist/lib")


def export_source(repo, destination, env):
    # Read the pinned Git objects, ignoring local edits. Do not fetch missing blobs
    # or modify the source checkout, its index or any reference.
    git = ["git", "--no-replace-objects", "-C", repo]
    entries = subprocess.check_output(git + ["ls-tree", "-rz", REVISION, "--", *SOURCES], env=env)
    items = {}
    for item in entries.split(b"\0"):
        if not item:
            continue
        fields, name = item.split(b"\t", 1)
        mode, kind, oid = fields.split()
        path = Path(os.fsdecode(name))
        require(kind == b"blob" and mode in (b"100644", b"100755") and
                not path.is_absolute() and ".." not in path.parts, "Unexpected source entry.")
        items[path] = (oid, mode)
    require(len(items) == 1730, "Incomplete Wine source file list.")
    # One batch avoids a separate Git process per header. A file is used for the
    # requests so a full pipe cannot block the response reader.
    with (destination.parent / "source-objects").open("x+b") as objects:
        objects.writelines(oid + b"\n" for oid, _ in items.values())
        objects.seek(0)
        with subprocess.Popen(git + ["cat-file", "--batch"], env=env, stdin=objects,
                              stdout=subprocess.PIPE) as child:
            for path, (oid, mode) in items.items():
                entry = child.stdout.readline().split()
                require(len(entry) == 3 and entry[:2] == [oid, b"blob"],
                        "Missing pinned Wine blob. Complete the sparse checkout.")
                size = int(entry[2])
                data = child.stdout.read(size)
                require(len(data) == size and child.stdout.read(1) == b"\n", "Incomplete Wine blob.")
                blob_id = hashlib.sha1(b"blob " + entry[2] + b"\0" + data).hexdigest().encode()
                require(blob_id == oid, "Wine blob differs from the pinned object.")
                out = destination / path
                out.parent.mkdir(exist_ok=True, parents=True)
                out.write_bytes(data)
                if mode == b"100755":
                    out.chmod(0o755)
            require(child.wait() == 0, "Wine source export failed.")


def filter_modules(source):
    # Generate only the tools, import library and two module targets. The
    # accessibility IDL belongs to a submodule absent from this sparse checkout.
    include = source / "include/Makefile.in"
    include.write_text("".join(line for line in include.read_text().splitlines(True)
                               if "wine/iaccessible2.idl" not in line))
    makefile = source / "dlls/ntdll/Makefile.in"
    head, rest = makefile.read_text().split("SOURCES = ", 1)
    files, tail = rest.split("EXTRA_OBJS =", 1)
    head = re.sub(r"^(IMPORTS|EXTRAINCL) .*\n", "", head, flags=re.M)
    head = head.replace("$(HWLOC_CFLAGS)", "$(HWLOC_CFLAGS) -DIS_WOW64_BUILD")
    native = [line for line in files.splitlines() if "unix/" in line]
    require(len(native) == 23, "Unexpected Unix module list.")
    files = "\n".join(native).strip().rstrip("\\").strip()
    makefile.write_text(head + "SOURCES = " + files + "\n\nEXTRA_OBJS =" + tail)


def make_template(status):
    marker = r"cat <<\_WINE_EOF >$tmp/makefile"
    require(status.count(marker) == 1, "Unexpected Wine configure template.")
    body = status.split(marker, 1)[1].partition("\n")[2]
    template, end_marker, _ = body.partition("\n_WINE_EOF")
    require(end_marker, "Incomplete Wine configure template.")
    start = template.index("\nSUBDIRS =")
    end = template.index("\n", template.index("\nDISABLED_SUBDIRS =") + 1)
    template = template[:start] + "\nSUBDIRS = " + MODULES + "\nDISABLED_SUBDIRS =" + template[end:]
    template = re.sub(r"^(TOP_INSTALL_LIB|EXTERNAL_SUBDIRS) =.*", r"\1 =", template, flags=re.M)
    # Pin the two PE timestamps to the Wine source commit at link time.
    for old, new in (
        ("-Wl,--build-id", f"-Wl,--build-id -Wl,-timestamp:{REVISION_TIME}"),
        (r"-Wl,-rpath,@loader_path\/", r"-Wl,-rpath,@loader_path\/ -Wl,-rpath,@loader_path/../../"),
        ('echo "wine-$(PACKAGE_VERSION)"', 'echo "wine-$(PACKAGE_VERSION)-forge-legacy"'),
    ):
        require(template.count(old) == 1, "Unexpected Wine build flags.")
        template = template.replace(old, new)
    return template + "\n"


def toolchain(work, bison):
    sysroot = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    host = re.search(r"^host: (\S+)", subprocess.check_output(["rustc", "-vV"], text=True), re.M)
    require(host, "Missing Rust host information.")
    tools = sysroot / "lib/rustlib" / host[1] / "bin"
    require((tools / "rust-lld").is_file() and (tools / "llvm-ar").is_file(),
            "Rust linker and LLVM archive tools required.")
    require("3.8.2" in subprocess.check_output([bison, "--version"], text=True).splitlines()[0],
            "Use GNU Bison 3.8.2.")
    bindir = work / "bin"
    bindir.mkdir()
    for link in ("ld.lld", "lld-link", "lld"):
        (bindir / link).symlink_to(tools / "rust-lld")
    (bindir / "llvm-dlltool").symlink_to(tools / "llvm-ar")
    (bindir / "bison").symlink_to(bison)
    return {
        "PATH": f"{bindir}:{tools}:/Library/Developer/CommandLineTools/usr/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(work), "LC_ALL": "C", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "file",
        "MACOSX_DEPLOYMENT_TARGET": "26.0", "ac_cv_func_pipe2": "no",
    }


def compile_pair(work, inputs, wine, env, log):
    source = work / "pe-modules"  # Wine embeds this relative name in its PE output.
    source.mkdir()
    output = work / "output"
    output.mkdir()

    def run(*command, cwd=output):
        subprocess.run(command, cwd=cwd, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)

    export_source(inputs / "wine-source", source, env)
    for patch in PATCHES:
        run("patch", "-s", "-p1", "-F", "0", "-i", inputs / patch, cwd=source)
    filter_modules(source)
    shutil.copytree(wine / "share/wine/nls", output / "nls")
    (source / "nls").symlink_to("../output/nls")
    disabled = "x wayland oss alsa pulse sane usb v4l2 pcap capi opencl cups freetype gstreamer ffmpeg"
    print("Configuring WineCX 11.23", flush=True)
    run("../pe-modules/configure", "--host=x86_64-apple-darwin24", "--build=x86_64-apple-darwin24",
        "--enable-archs=x86_64", "--disable-tests", *("--without-" + k for k in disabled.split()),
        "--prefix=/opt/whiskywine", "--no-create", "CC=/usr/bin/clang -arch x86_64",
        "CXX=/usr/bin/clang++ -arch x86_64", "CFLAGS=-O3 -Wno-error=implicit-function-declaration",
        "CROSSCFLAGS=-O3")
    run("./config.status", "include/config.h", "tools/makedep")
    (output / "minimal.in").write_text(make_template((output / "config.status").read_text()))
    run("tools/makedep", "-C", "-iminimal.in")
    print("Compiling the native and Windows components", flush=True)
    native = Path("dlls/ntdll/ntdll.so")
    windows = Path("dlls/kernelbase") / WINDOWS
    run("make", "-j6", native, windows)
    run("codesign", "-s", "-", "-i", "local.forge.ntdll.legacy", native)
    run("codesign", "--verify", "--strict", native)
    return {NATIVE: output / native, WINDOWS: output / windows}


def windows_api(path):
    with path.open("rb") as dll:
        dll.seek(64)
        require(dll.read(16) == b"Wine builtin DLL", "Unexpected kernelbase format.")
    table = subprocess.check_output(["/usr/bin/objdump", "-p", path], text=True)
    require("Export Table:" in table, "Missing kernelbase exports.")
    imports = re.findall(r"DLL Name: (\S+)", table)
    exports = set(re.findall(r"^[ \t]*(\d+)\s+0x[a-f0-9]+\s+(\S+)",
                             table.split("Export Table:", 1)[1], re.M))
    require(imports == ["ntdll.dll"] and len(exports) == 1339, "Unexpected kernelbase interface.")
    return exports


def verify_pair(modules, files):
    require(windows_api(modules / WINDOWS) == windows_api(files[WINDOWS]),
            "Windows exports differ from the reference runtime.")
    with files[WINDOWS].open("rb") as dll:
        dll.seek(60)
        dll.seek(int.from_bytes(dll.read(4), "little"))
        header = dll.read(12)
        require(len(header) == 12 and header.startswith(b"PE\0\0\x64\x86") and
                int.from_bytes(header[8:], "little") == REVISION_TIME,
                "Expected a Win64 DLL linked with the pinned source timestamp.")
    for flag in ("-gjU", "-gju"):
        def symbols(path):
            return set(subprocess.check_output(["/usr/bin/nm", flag, path], text=True).splitlines())
        original = symbols(modules / NATIVE)
        require(original and original == symbols(files[NATIVE]), "Native module interface mismatch.")


def build(args):
    work, target = fresh(args.name, LOCAL)
    archive = LOCAL / "downloads/Libraries.tar.gz"
    inputs = LOCAL / "research"
    kit = args.kit.resolve(strict=True)
    require(hasattr(tarfile, "data_filter"), "Use Python 3.12 or newer for filtered archive extraction.")
    verify_inputs(archive, inputs, kit)
    print("Verified WineCX archive, patches and Apple evaluation components.")
    if not args.build:
        print("Dry run. Add --build to compile into a new local runtime.")
        return
    work.mkdir(parents=True, mode=0o700)
    env = toolchain(work, args.bison.resolve(strict=True))
    staging = work / "runtime"
    staging.mkdir(mode=0o700)
    with tarfile.open(archive) as package:
        package.extractall(staging, filter="data")
    wine = staging / "Libraries/Wine"
    modules = wine / "lib/wine"
    with (work / "build.log").open("xb") as log:
        files = compile_pair(work, inputs, wine, env, log)
    verify_pair(modules, files)
    for relative, file in files.items():
        dest = modules / relative
        require(dest.resolve() == dest and dest.is_file(), "Unexpected library destination.")
        file.replace(dest)
        print(relative, digest(dest), flush=True)
    for name in NOTICES:
        shutil.copy2(kit / name, staging)
    subprocess.run(["/usr/bin/ditto", kit / "redist/lib", wine / "lib"], check=True)
    verify_apple(wine / "lib")
    require(not target.exists() and not target.is_symlink(), "Destination already exists.")
    staging.rename(target)
    print("Staged under .local/" + target.name + ". Run smoke, smoke32, probe and present in fresh prefixes.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="new build name under .local")
    parser.add_argument("--kit", type=Path, required=True, help="approved, mounted Apple evaluation volume")
    parser.add_argument("--bison", type=Path, default=LOCAL / "research/build-tools/bin/bison")
    parser.add_argument("--build", action="store_true", help="compile and stage after checking inputs")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        print("Build stopped.", error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
