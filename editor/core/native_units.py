"""Stable C++ translation units for incremental Windows/Linux game builds."""
from hashlib import sha256
import json
from pathlib import Path

from .codegen import CppEmitter, cpp_string, export_runtime, quoted
from .document import write_text_if_changed


def export_desktop(ir, directory):
    """Emit the standalone C++ export and incremental build inputs in one pass."""
    directory = Path(directory)
    export_runtime(ir, directory)
    source = directory / 'game.generated.cpp'
    manifest = export_units(ir, directory / 'native', standalone=source)
    return source, manifest


def export_units(ir, directory, *, standalone=None):
    """Publish a source list last. Only changed units get new timestamps for Ninja."""
    directory = Path(directory)
    sources = {}
    changed = 0

    def save(name, source):
        nonlocal changed
        filename = name + '.cpp'
        changed += write_text_if_changed(directory / filename, source)
        sources[filename] = source

    # Separate the large literal from all C++ templates. Editing a scene property
    # then recompiles only this data object, with no dependency on engine headers.
    data = json.dumps(ir, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    save('program_data', f'extern const char NodeProgramData[] = {quoted(data)};\n')
    project = 'scenes' in ir
    scenes = ir['scenes'] if project else {'main': ir}
    includes = '#include "node_code.hpp"\n#include <tuple>\n'
    dispatcher = [includes, 'extern const char NodeProgramData[];',
                  'rt::Json CompiledProgram() { return rt::Json::parse(NodeProgramData); }']
    scene = 'p.at("scenes").at(p.at("entry_scene").get<std::string>())' if project else 'p'
    dispatcher.append('rt::Json CompiledScene() { auto p=CompiledProgram(); return ' + scene + '.at("scene"); }')
    namespaces = {}
    for key, program in scenes.items():
        namespace = 'scene_' + sha256(key.encode('utf8')).hexdigest()[:24]
        namespaces[key] = namespace
        units = {}
        CppEmitter().generate(program, units=units)
        for name, body in units.items():
            prefix = includes
            local = ''
            if name == 'bindings' and 'continuations' in program:
                prefix += 'rt::Json CompiledProgram();\n'
                if project:
                    local = ('static rt::Json CompiledProgram() { return ::CompiledProgram().at("scenes").at('
                             + cpp_string(key) + '); }\n')
            save(namespace + '_' + name, prefix + 'namespace ' + namespace + ' {\n' + local + body + '\n}\n')
    for name in ('BindEvents', 'OnStart', 'OnUpdate', 'OnFixedUpdate', 'OnLateUpdate', 'OnQuit', 'OnSceneLoaded'):
        for namespace in namespaces.values():
            dispatcher.append(f'namespace {namespace} {{ void {name}(rt::Ctx&); }}')
        dispatcher.append(f'void {name}(rt::Ctx& ctx) {{')
        for key, namespace in namespaces.items():
            check = f'if(ctx.scene_name == {cpp_string(key)}) ' if project else ''
            dispatcher.append(f'{check}return {namespace}::{name}(ctx);')
        if project:
            dispatcher.append('throw std::runtime_error("Unknown compiled scene");')
        dispatcher.append('}')
    save('dispatch', '\n'.join(dispatcher) + '\n')
    if standalone is not None:
        write_text_if_changed(standalone, '// Generated file. Do not edit.\n' + '\n'.join(sources.values()))
    manifest = directory / 'sources.txt'
    write_text_if_changed(manifest, '\n'.join(sorted(sources)) + '\n')
    print(f'Native graph: {changed}/{len(sources)} source units changed', flush=True)
    return manifest
