#!/usr/bin/env python3
"""Build the v1.7.4 macOS app with standalone Swift 6.2 and the local Xcode tools."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "ExcalidrawZ"
PROJECT = ROOT / "ExcalidrawZ.xcodeproj"
TARGET = "x86_64-apple-macosx12.0"
APP_TARGET = "397E4652295838CF003B824B"
PREVIEW_TARGET = "3987A5062CB54B200054D7D5"
WEB_CORE_VERSION = "2026-05-02T12:54:00Z-3076658a"


def command(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def copy(source, destination):
    if source.is_dir():
        shutil.copytree(source, destination, dirs_exist_ok=True, symlinks=True)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != content:
        path.write_text(content)


def write_plist(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = plistlib.dumps(value, fmt=plistlib.FMT_BINARY)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def sources(path):
    return sorted(file for file in path.rglob("*.swift") if not any(
        parent.suffix == ".docc" for parent in file.parents
    ))


def project_sources():
    raw = subprocess.check_output(
        ["plutil", "-convert", "json", "-o", "-", PROJECT / "project.pbxproj"]
    )
    project = json.loads(raw)
    objects = project["objects"]
    locations = {}

    def collect(group, parent):
        path = parent / group.get("path", "")
        for child_id in group.get("children", []):
            child = objects[child_id]
            locations[child_id] = path / child.get("path", "")
            if child["isa"] == "PBXGroup":
                collect(child, path)

    collect(objects[objects[project["rootObject"]]["mainGroup"]], ROOT)
    result = {}
    for target_id in (APP_TARGET, PREVIEW_TARGET):
        target = objects[target_id]
        target_sources = set()
        for phase_id in target["buildPhases"]:
            phase = objects[phase_id]
            if phase["isa"] == "PBXSourcesBuildPhase":
                for file_id in phase["files"]:
                    path = locations[objects[file_id]["fileRef"]]
                    if path.suffix == ".swift":
                        target_sources.add(path)
        groups = set(target["fileSystemSynchronizedGroups"])
        for group_id, group in objects.items():
            if group["isa"] != "PBXFileSystemSynchronizedRootGroup":
                continue
            paths = {
                locations[group_id] / path
                for exception_id in group.get("exceptions", [])
                if objects[exception_id]["target"] == target_id
                for path in objects[exception_id]["membershipExceptions"]
                if path.endswith(".swift")
            }
            if group_id in groups:
                target_sources.update(set(sources(locations[group_id])) - paths)
            else:
                target_sources.update(paths)
        result[target_id] = sorted(target_sources)
    return result


SWIFT_KEYWORDS = {"continue", "default", "repeat", "return"}
FORMAT_ARGUMENT = re.compile(r"%(?:(\d+)\$)?(lld|ld|d|@|%)")


def localization(catalog_path, resource_directory):
    catalog = json.loads(catalog_path.read_text())
    translations = {}
    for key, entry in catalog["strings"].items():
        for language, translation in entry.get("localizations", {}).items():
            value = translation["stringUnit"]["value"]
            translations.setdefault(language, {})[key] = value
    for language, strings in translations.items():
        write_plist(resource_directory / f"{language}.lproj/Localizable.strings", strings)
    return translations[catalog["sourceLanguage"]]


def localization_accessors(translations, destination):
    entries = []
    for key, value in translations.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key):
            raise ValueError(f"Unsupported Swift localization key: {key}")
        name = key[:1].lower() + key[1:]
        identifier = f"`{name}`" if name in SWIFT_KEYWORDS else name
        arguments = {}
        for position, formatter in FORMAT_ARGUMENT.findall(value):
            if formatter == "%":
                continue
            index = int(position) if position else len(arguments) + 1
            arguments[index] = "String" if formatter == "@" else "Int"
        if arguments:
            parameters = ", ".join(f"_ value{i}: {t}" for i, t in sorted(arguments.items()))
            values = ", ".join(f"value{i}" for i in sorted(arguments))
            entries.append(
                f'        static func {identifier}({parameters}) -> Localizable {{\n'
                f'            Localizable(key: "{key}", interpolate: {{ interpolation in\n'
                + "".join(
                    f"                interpolation.appendInterpolation(value{i})\n"
                    for i in sorted(arguments)
                )
                + f"            }}, arguments: [{values}])\n"
                "        }"
            )
        else:
            entries.append(
                f'        static var {identifier}: Localizable {{ Localizable(key: "{key}") }}'
            )

    swift = """
import Foundation
import SwiftUI

extension String {
    struct Localizable {
        let key: StaticString
        let arguments: [any CVarArg]
        let defaultValue: String.LocalizationValue

        init(
            key: StaticString,
            interpolate: (inout String.LocalizationValue.StringInterpolation) -> Void = { _ in },
            arguments: [any CVarArg] = []
        ) {
            self.key = key
            self.arguments = arguments
            var interpolation = String.LocalizationValue.StringInterpolation(
                literalCapacity: 0,
                interpolationCount: arguments.count
            )
            interpolate(&interpolation)
            defaultValue = String.LocalizationValue(stringInterpolation: interpolation)
        }

KEYS
    }

    init(localizable: Localizable, locale: Locale? = nil) {
        let format = Bundle.main.localizedString(
            forKey: String(describing: localizable.key),
            value: nil,
            table: "Localizable"
        )
        if localizable.arguments.isEmpty {
            self = format
        } else {
            self.init(format: format, locale: locale, arguments: localizable.arguments)
        }
    }
}

extension Text {
    init(localizable: String.Localizable) {
        self.init(AttributedString(
            localized: localizable.key,
            defaultValue: localizable.defaultValue,
            table: "Localizable"
        ))
    }
}

extension LocalizedStringKey {
    init(localizable: String.Localizable) {
        self.init(String(localizable: localizable))
    }
}

extension LocalizedStringKey {
    static func localizable(_ localizable: String.Localizable) -> LocalizedStringKey {
        LocalizedStringKey(localizable: localizable)
    }
}
""".lstrip()
    write(destination, swift.replace("KEYS", "\n".join(entries)))


def without_previews(source):
    # The SwiftUI preview macro is unavailable in the standalone compiler used here.
    lines = source.splitlines(keepends=True)
    result = []
    skipping = False
    depth = 0
    for index, line in enumerate(lines):
        if (
            not skipping
            and line.startswith("@available")
            and index + 1 < len(lines)
            and re.match(r"^#Preview(?:\([^\n]*\))?\s*\{", lines[index + 1])
        ):
            continue
        if not skipping and re.match(r"^#Preview(?:\([^\n]*\))?\s*\{", line):
            skipping = True
            depth = line.count("{") - line.count("}")
            if depth <= 0:
                skipping = False
            continue
        if skipping:
            depth += line.count("{") - line.count("}")
            if depth <= 0:
                skipping = False
            continue
        result.append(line)
    return "".join(result)


def stage_swift(paths, destination):
    staged = []
    for path in paths:
        original = path.read_text()
        source = without_previews(original)
        if "PhotosPickerItem" in source and "import PhotosUI\n" in source:
            source = source.replace("import PhotosUI\n", "import PhotosUI\nimport _PhotosUI_SwiftUI\n")
        if "VideoPlayer(" in source and "import AVKit\n" in source:
            source = source.replace("import AVKit\n", "import AVKit\nimport _AVKit_SwiftUI\n")
        if path.name == "HTTPRequest.swift":
            source = source.replace(
                "@TaskLocal static var matchedRoute: HTTPRoute?",
                "static let matchedRouteStorage = TaskLocal<HTTPRoute?>(wrappedValue: nil)\n"
                "    static var matchedRoute: HTTPRoute? { matchedRouteStorage.get() }",
            )
        if path.name == "HTTPServer.swift":
            source = source.replace(
                "@TaskLocal static var preferConnectionsDiscarding = true",
                "private static let preferConnectionsDiscardingStorage = TaskLocal(wrappedValue: true)\n"
                "    static var preferConnectionsDiscarding: Bool { preferConnectionsDiscardingStorage.get() }",
            )
        if path.name == "RoutedHTTPHandler.swift":
            source = source.replace("HTTPRequest.$matchedRoute", "HTTPRequest.matchedRouteStorage")
        if path.name == "CreateRoomSheetView.swift":
            source = source.replace(".tint(.accent)", ".tint(Color.accentColor)")
        if path.name == "ExcalidrawFileBrowser.swift":
            source = source.replace("Color.accent)", "Color.accentColor)")
        if path.name == "Paywall.swift":
            source = re.sub(
                r"    @available\(macOS 14\.0, iOS 17\.0, \*\)\n"
                r"    @MainActor @ViewBuilder\n"
                r"    private func modernView\(\) -> some View \{.*?\n    \}\n",
                "",
                source,
                flags=re.S,
            )
            source = source.replace(".init(color: .accent,", ".init(color: Color.accentColor,")
        if path.name == "RegularPlansView.swift":
            source = source.replace(".stroke(.accent)", ".stroke(Color.accentColor)")
            source = source.replace(".shadow(color: .accent,", ".shadow(color: Color.accentColor,")
        if source == original:
            staged.append(path)
        else:
            target = destination / path.relative_to(ROOT)
            write(target, source)
            staged.append(target)
    return staged


def module_bundle(package, module, contents, resources, derived):
    name = f"{package}_{module}"
    bundle = resources / (name + ".bundle") / "Contents"
    write_plist(bundle / "Info.plist", {
        "CFBundleIdentifier": f"org.swift.swiftpm.{name}",
        "CFBundleName": name,
        "CFBundlePackageType": "BNDL",
        "CFBundleDevelopmentRegion": "en",
    })
    target = bundle / "Resources"
    target.mkdir(parents=True, exist_ok=True)
    for file in contents:
        if file.suffix == ".xcstrings":
            localization(file, target)
        elif file.suffix == ".xcassets":
            command(
                "xcrun", "actool", "--compile", target, "--platform", "macosx",
                "--minimum-deployment-target", "12.0", file, stdout=subprocess.DEVNULL,
            )
        else:
            copy(file, target / file.name)
    if module not in {"ChocofordUI", "MathJaxSwift", "Vortex"}:
        return []
    accessor = derived / module / "BundleModule.swift"
    write(accessor, f"""import Foundation

extension Bundle {{
    static let module: Bundle = {{
        guard let url = Bundle.main.resourceURL?.appendingPathComponent("{name}.bundle"),
              let bundle = Bundle(url: url) else {{
            fatalError("Missing resource bundle {name}")
        }}
        return bundle
    }}()
}}
""")
    return [accessor]


def patch_canvas_panning(source_code):
    scroll_update = (
        "this.translateCanvas({scrollX:this.state.scrollX-d/this.state.zoom.value,"
        "scrollY:this.state.scrollY-u/this.state.zoom.value})"
    )
    finish_pan = "l=En(jd=()=>{jd=null,Bm=!1"
    flush_pan = "window.removeEventListener(ie.BLUR,l),a.flush()"
    if any(source_code.count(anchor) != 1 for anchor in (scroll_update, finish_pan, flush_pan)):
        raise ValueError("Unexpected canvas panning handler in the v1.7.4 web core")

    # Apply each viewport delta to the latest queued React state.
    source_code = source_code.replace(scroll_update, """
        if (d !== 0 || u !== 0) {
            this.translateCanvas(({ scrollX, scrollY, zoom }) => ({
                scrollX: scrollX - d / zoom.value,
                scrollY: scrollY - u / zoom.value,
            }));
        }
    """)
    source_code = source_code.replace(finish_pan, "l=En(jd=releaseEvent=>{jd=null,Bm=!1")

    # The release can arrive before a pointermove at the same coordinates.
    return source_code.replace(flush_pan, """window.removeEventListener(ie.BLUR,l);
        if (releaseEvent?.type === ie.POINTER_UP &&
            (n.pointerId === undefined || releaseEvent.pointerId === n.pointerId)) {
            a(releaseEvent);
        }
        a.flush();
    """)


def copy_web_core(destination):
    source = APP / "Resources/excalidraw-latest"
    version = json.loads((source / "version.json").read_text())["version"]
    if version != WEB_CORE_VERSION:
        raise ValueError(f"Expected Excalidraw web core {WEB_CORE_VERSION}, found {version}")
    copy(source, destination)

    # The v1.7.4 web core waits for different element IDs after a synthetic file drop.
    # Use the existing scene loader so empty scenes and same-file reloads also complete.
    entry = destination / "assets/index-BCBM18Ns.js"
    source_code = (source / entry.relative_to(destination)).read_text()
    editor_api = "resetScene:this.resetScene,getSceneElementsIncludingDeleted:"
    scene_start = "if(r.type===xe.excalidraw)this.resetScene(),Ld(s.concat(r.data.elements))"
    scene_loaded = "setTimeout(()=>{this.resetHistory()},200);else if(r.type===xe.excalidrawlib)"
    drop_start = "cB=async(e,t={})=>{"
    drop_end = "},Ite=async"
    anchors = (editor_api, scene_start, scene_loaded, drop_start, drop_end)
    if any(source_code.count(anchor) != 1 for anchor in anchors):
        raise ValueError("Unexpected scene loader in the v1.7.4 web core")

    source_code = source_code.replace(editor_api, """loadNativeScene: async (file) => {
        const elementCount = await this.loadFileToCanvas(file, null);
        if (typeof elementCount !== "number") {
            throw new Error("Could not load the Excalidraw scene");
        }
        await new Promise(resolve => this.setState(null, resolve));
        return elementCount;
    }, """ + editor_api)
    source_code = source_code.replace(scene_start, "if(r.type===xe.excalidraw){this.resetScene();Ld(s.concat(r.data.elements))")
    source_code = source_code.replace(scene_loaded, """setTimeout(() => this.resetHistory(), 200);
        return this.getSceneElements().length;
    } else if (r.type === xe.excalidrawlib)""")
    start = source_code.index(drop_start)
    end = source_code.index(drop_end, start)
    source_code = source_code[:start] + """cB = async (file, metadata = {}) => {
        const api = window.excalidrawZHelper?._api;
        if (!api) {
            throw new Error("Excalidraw editor is not ready");
        }
        const startedAt = metadata.startedAt ?? Date.now();
        const elementCount = await api.loadNativeScene(file);
        return { ...metadata, elementCount, durationMs: Date.now() - startedAt };
    """ + source_code[end:]
    write(entry, patch_canvas_panning(source_code))


def prepare_app(build, bundle):
    derived = build / "sources"
    support = build / "resources"
    support.mkdir(parents=True, exist_ok=True)
    catalog = support / "Assets.xcassets"
    copy(APP / "Assets.xcassets", catalog)
    for svg in (catalog / "Symbols").rglob("*.svg"):
        source = APP / "Assets.xcassets" / svg.relative_to(catalog)
        write(svg, re.sub(r"Template v\.\d+\.\d+", "Template v.3.0", source.read_text()))
    command(
        "xcrun", "actool", "--compile", support, "--platform", "macosx",
        "--minimum-deployment-target", "12.0", "--app-icon", "AppIcon",
        "--accent-color", "AccentColor", "--output-partial-info-plist",
        support / "asset-info.plist", catalog, stdout=subprocess.DEVNULL
    )
    old_sdk = output("xcrun", "--sdk", "macosx", "--show-sdk-path")
    model = APP / "Model.xcdatamodeld"
    app_module = derived / "CoreData"
    app_module.mkdir(parents=True, exist_ok=True)
    command(
        "xcrun", "momc", "--sdkroot", old_sdk, "--module", "ExcalidrawZ",
        "--macosx-deployment-target", "12.0", model, support / "Model.momd"
    )
    command(
        "xcrun", "momc", "--sdkroot", old_sdk, "--action", "generate", "--swift-version", "5.0",
        "--module", "ExcalidrawZ", "--macosx-deployment-target", "12.0", model, app_module
    )

    app_bundle = bundle / "Contents"
    preview = app_bundle / "PlugIns/QuickLookPreviewExtension.appex/Contents"
    resources = app_bundle / "Resources"
    preview_resources = preview / "Resources"
    for folder in (app_bundle / "MacOS", preview / "MacOS", resources, preview_resources):
        folder.mkdir(parents=True, exist_ok=True)
    for name in ("AppIcon.icns", "Assets.car", "Model.momd"):
        copy(support / name, resources / name)
    copy_web_core(resources / "excalidraw-latest")
    for name in ("FakeDrop.js", "FakeSaveCommand.js", "FakeToggleColorMode.js",
                 "overwrite_console.js", "template.excalidraw"):
        copy(APP / "Resources" / name, resources / name)
    copy(APP / "Resources/overwrite_console.js", preview_resources / "overwrite_console.js")
    copy(ROOT / "CHANGELOG.md", resources / "CHANGELOG.md")
    for name in ("Store.storekit", "SyncedStore.storekit"):
        copy(APP / name, resources / name)
    secrets = ROOT / "Config/Secrets.plist"
    if secrets.exists():
        copy(secrets, resources / secrets.name)
    else:
        write_plist(resources / "Secrets.plist", {"COLLAB_URL": "https://excalidraw.com"})

    translations = localization(APP / "Localizable.xcstrings", resources)
    localization(APP / "Localizable.xcstrings", preview_resources)
    localization_file = derived / "Localizable.swift"
    localization_accessors(translations, localization_file)
    info = plistlib.loads((APP / "Info.plist").read_bytes())
    info.update(plistlib.loads((support / "asset-info.plist").read_bytes()))
    identifiers = {
        "CFBundleIdentifier": "com.chocoford.excalidraw.local",
        "CFBundleVersion": "60",
        "CFBundleShortVersionString": "1.7.4",
        "CFBundleDevelopmentRegion": "en",
        "CFBundleDisplayName": "ExcalidrawZ",
        "LSMinimumSystemVersion": "12.0",
    }
    info.update(identifiers,
        CFBundleExecutable="ExcalidrawZ", CFBundleName="ExcalidrawZ", CFBundlePackageType="APPL",
        LSApplicationCategoryType="public.app-category.productivity",
        LSSupportsOpeningDocumentsInPlace=True, ITSAppUsesNonExemptEncryption=False,
        SUEnableAutomaticChecks=False,
    )
    write_plist(app_bundle / "Info.plist", info)
    preview_info = plistlib.loads((ROOT / "QuickLookPreviewExtension/Info.plist").read_bytes())
    preview_info.update(identifiers,
        CFBundleIdentifier=identifiers["CFBundleIdentifier"] + ".QuickLookPreviewExtension",
        CFBundleExecutable="QuickLookPreviewExtension", CFBundleName="QuickLookPreviewExtension",
        CFBundleDisplayName="QuickLookPreviewExtension", CFBundlePackageType="XPC!",
    )
    preview_info["NSExtension"]["NSExtensionPrincipalClass"] = "QuickLookPreviewExtension.PreviewViewController"
    write_plist(preview / "Info.plist", preview_info)
    module_sources = project_sources()
    main = stage_swift(module_sources[APP_TARGET], derived / "AppSources") + sources(app_module) + [localization_file]
    quicklook = stage_swift(module_sources[PREVIEW_TARGET], derived / "QuickLookSources") + [localization_file]
    return app_bundle, preview, main, quicklook


def module_specs(deps, resources, derived):
    def spec(name, path, requires=(), flags=(), extra=()):
        return name, sources(deps / path) + list(extra), requires, flags

    choco = deps / "chocofordkit/Sources/UI/Resources"
    mathjax = deps / "mathjaxswift/Sources/MathJaxSwift/Resources"
    vortex = deps / "vortex/Sources/Vortex"
    choco_resources = module_bundle("ChocofordKit", "ChocofordUI", choco.iterdir(), resources, derived)
    mathjax_resources = module_bundle("MathJaxSwift", "MathJaxSwift", mathjax.iterdir(), resources, derived)
    vortex_resources = module_bundle(
        "Vortex", "Vortex", [vortex / "Resources/Assets.xcassets"], resources, derived,
    )
    concurrency = ("-enable-experimental-feature", "StrictConcurrency")
    return [
        spec("Logging", "swift-log/Sources/Logging", flags=(
            "-swift-version", "6",
            "-enable-upcoming-feature", "ExistentialAny",
            "-enable-upcoming-feature", "MemberImportVisibility",
            "-enable-upcoming-feature", "InternalImportsByDefault",
            "-enable-upcoming-feature", "NonisolatedNonsendingByDefault",
        )),
        spec("FlyingSocks", "flyingfox/FlyingSocks/Sources", flags=(
            "-swift-version", "6", "-enable-upcoming-feature", "ExistentialAny",
        )),
        spec("FlyingFox", "flyingfox/FlyingFox/Sources", ("FlyingSocks",), (
            "-swift-version", "6", "-enable-upcoming-feature", "ExistentialAny",
        )),
        spec("NetworkImage", "networkimage/Sources/NetworkImage", flags=("-swift-version", "6")),
        spec("MarkdownUI", "swift-markdown-ui/Sources/MarkdownUI", ("NetworkImage",)),
        spec("SwiftUIIntrospect", "swiftui-introspect/Sources", flags=(
            "-swift-version", "6", "-enable-upcoming-feature", "ExistentialAny",
            "-enable-upcoming-feature", "InternalImportsByDefault",
        )),
        spec("ChocofordEssentials", "chocofordkit/Sources/Essentials", flags=concurrency),
        spec("SFSafeSymbols", "sfsafesymbols/Sources/SFSafeSymbols"),
        spec("ShapeBuilder", "shapebuilder/Sources/ShapeBuilder"),
        spec("AlertToast", "alerttoast/Sources/AlertToast"),
        spec("SwiftyAlert", "swiftyalert/Sources/SwiftyAlert", ("AlertToast",), concurrency),
        spec("Shimmer", "swiftui-shimmer/Sources/Shimmer"),
        spec("SplitView", "splitview/Sources/SplitView", flags=concurrency),
        spec("Kingfisher", "kingfisher/Sources"),
        spec("ChocofordUI", "chocofordkit/Sources/UI", (
            "ChocofordEssentials", "Logging", "SwiftUIIntrospect", "SFSafeSymbols",
            "ShapeBuilder", "SwiftyAlert", "Shimmer", "SplitView", "Kingfisher",
        ), concurrency, choco_resources),
        spec("FSEventsWrapper", "fseventswrapper/Sources/FSEventsWrapper"),
        spec("MathJaxSwift", "mathjaxswift/Sources/MathJaxSwift", extra=mathjax_resources),
        spec("SmoothGradient", "smoothgradient/Sources/SmoothGradient"),
        spec("Vortex", "vortex/Sources/Vortex", extra=vortex_resources),
        spec("Zlib", "zlib/Sources/Zlib"),
    ]


def compile_app(options, bundle):
    deps, build, toolchain, sdk = (
        options.dependencies, options.output, options.toolchain, options.sdk,
    )
    objects = build / "objects"
    objects.mkdir(parents=True, exist_ok=True)
    swift = toolchain / "usr/bin/swiftc"
    sparkle = deps / "sparkle/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework"
    cache = build / "module-cache"
    cmark = deps / "swift-cmark"
    common = (
        swift, "-sdk", sdk, "-target", TARGET, "-module-cache-path", cache,
        "-I", objects, "-F", sparkle.parent, "-I", cmark / "src/include",
        "-I", cmark / "extensions/include", "-plugin-path", toolchain / "usr/lib/swift/host/plugins",
        "-parse-as-library", "-swift-version", "5",
    )
    app, preview, app_sources, preview_sources = prepare_app(build, bundle)
    resources = app / "Resources"
    module_list = module_specs(deps, resources, build / "sources")
    for name, path in (
        ("Kingfisher_Kingfisher", deps / "kingfisher/Sources/PrivacyInfo.xcprivacy"),
        ("SmoothGradient_SmoothGradient", deps / "smoothgradient/Sources/SmoothGradient/PrivacyInfo.xcprivacy"),
    ):
        if path.exists():
            package, module = name.split("_")
            module_bundle(package, module, [path], resources, build / "sources")

    def compilable(object_file, inputs):
        return not object_file.exists() or any(
            path.stat().st_mtime_ns > object_file.stat().st_mtime_ns for path in inputs
        )

    clang = toolchain / "usr/bin/clang"
    c_sources = sorted((cmark / "src").glob("*.c")) + sorted((cmark / "extensions").glob("*.c"))
    c_outputs = [objects / ("cmark-" + source.stem + ".o") for source in c_sources]

    def compile_c(pair):
        source, target = pair
        if compilable(target, [source]):
            command(
                clang, "-target", TARGET, "-isysroot", sdk,
                "-I", cmark / "src/include", "-I", cmark / "extensions/include",
                "-I", cmark / "src", "-I", cmark / "extensions", "-O2", "-c", source, "-o", target,
            )

    def compile_module(spec):
        name, files, requires, flags = spec
        if not files:
            return None
        if name == "SFSafeSymbols":
            files = [file for file in files if file.parent.name != "AppIntents"]
            button = next(file for file in files if file.name == "Button+SFSymbol.swift")
            marker = "@available(iOS 17.0, macOS 14.0, tvOS 17.0, watchOS 10.0, *)"
            source = button.read_text().split(marker, 1)[0].replace("import AppIntents\n", "")
            replacement = build / "sources/SFSafeSymbols" / button.name
            write(replacement, source + "#endif\n")
            files = [replacement if file == button else file for file in files]
        paths = stage_swift(files, build / "sources")
        module = objects / f"{name}.swiftmodule"
        target = objects / f"{name}.o"
        dependencies = [objects / f"{item}.swiftmodule" for item in requires]
        if not module.exists() or compilable(target, [*paths, *dependencies]):
            print(f"Compiling {name}", flush=True)
            package_name = "FlyingFox" if name == "FlyingSocks" else name
            command(
                *common, *flags, "-D", "SWIFT_PACKAGE", "-module-name", name, "-package-name", package_name,
                "-emit-module", "-emit-module-path", module, "-emit-object",
                "-whole-module-optimization", "-o", target, *paths,
            )
        return target

    with ThreadPoolExecutor(max_workers=options.jobs) as pool:
        c_tasks = [pool.submit(compile_c, pair) for pair in zip(c_sources, c_outputs)]
        remaining = list(module_list)
        swift_objects = {}
        while remaining:
            ready = [spec for spec in remaining if set(spec[2]) <= swift_objects.keys()]
            if not ready:
                raise RuntimeError("Swift module dependency cycle")
            for spec, result in zip(ready, pool.map(compile_module, ready)):
                if result is not None:
                    swift_objects[spec[0]] = result
                remaining.remove(spec)
        for task in c_tasks:
            task.result()
    missing = [spec[0] for spec in module_list if spec[0] not in swift_objects]
    if missing:
        raise ValueError(f"Missing Swift dependencies: {', '.join(missing)}")

    print("Compiling ExcalidrawZ", flush=True)
    for name, paths in (("ExcalidrawZ", app_sources), ("QuickLookPreviewExtension", preview_sources)):
        target = objects / f"{name}.o"
        if compilable(target, [*paths, *swift_objects.values()]):
            command(
                *common, "-D", "LOCAL_MACOS_BUILD", "-module-name", name,
                "-emit-object", "-whole-module-optimization",
                "-o", target, *paths,
            )

    print("Linking ExcalidrawZ", flush=True)
    linker = (
        swift, "-sdk", sdk, "-target", TARGET, "-F", sparkle.parent,
        "-Xlinker", "-dead_strip",
    )
    copy(sparkle, app / "Frameworks/Sparkle.framework")
    command(
        *linker, "-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks",
        "-framework", "Sparkle", "-o", app / "MacOS/ExcalidrawZ",
        objects / "ExcalidrawZ.o", *swift_objects.values(), *c_outputs,
    )
    command(
        *linker, "-Xlinker", "-e", "-Xlinker", "_NSExtensionMain", "-framework", "Foundation",
        "-o", preview / "MacOS/QuickLookPreviewExtension",
        objects / "QuickLookPreviewExtension.o", *swift_objects.values(), *c_outputs,
    )
    for name in ("Kingfisher_Kingfisher", "ChocofordKit_ChocofordUI"):
        bundle = resources / (name + ".bundle")
        if bundle.exists():
            copy(bundle, preview / "Resources" / bundle.name)
    entitlement_file = build / "quicklook-entitlements.plist"
    entitlement_file.write_bytes(plistlib.dumps(
        {"com.apple.security.app-sandbox": True}, fmt=plistlib.FMT_XML
    ))
    command("codesign", "--force", "--sign", "-", "--entitlements", entitlement_file, preview.parent)
    command("codesign", "--force", "--sign", "-", app.parent)
    command("codesign", "--verify", "--deep", "--strict", app.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", required=True, type=Path)
    parser.add_argument("--sdk", required=True, type=Path)
    parser.add_argument("--dependencies", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    for attribute in ("toolchain", "sdk", "dependencies", "output"):
        setattr(options, attribute, getattr(options, attribute).resolve())
    options.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="package-", dir=options.output) as directory:
        staging = Path(directory)
        destination = options.output / "ExcalidrawZ.app"
        bundle = staging / destination.name
        compile_app(options, bundle)
        previous = staging / "previous.app"
        if destination.exists():
            destination.rename(previous)
        try:
            bundle.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise
    print(destination)


if __name__ == "__main__":
    main()
