"""Project-declared sources shared by a portable app preview and its exports."""
from dataclasses import dataclass, field
from pathlib import Path
import json
import re
from .registry import ROOT


@dataclass
class AppSources:
    styles: str = ''
    scripts: str = ''
    functions: dict = field(default_factory=dict)
    paths: tuple = ()
    language: str = ''
    icons: dict = field(default_factory=dict)

    def function_script(self):
        return '\n'.join(f'globalThis[{json.dumps(name)}] = ({body}\n);' for name,body in self.functions.items())


class PreviewSources:
    """Per-preview cache. A file notification takes priority over unchanged metadata."""

    def __init__(self):
        self.entries = {}
        self.reads = []

    def invalidate(self, path):
        self.entries.pop(Path(path), None)

    def read(self, path):
        stat = path.stat()
        signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        previous = self.entries.get(path)
        if previous and previous[0] == signature:
            return previous[1]
        self.reads.append(path)
        value = path.read_text('utf-8-sig')
        self.entries[path] = (signature, value)
        return value


def app_sources(root, project, layout_id, *, cache=None):
    if cache:
        cache.reads.clear()
    spec = project.get('portable_app', {})
    if not isinstance(spec,dict):
        raise ValueError('portable_app must be an object')
    if spec.get('layout') != layout_id:
        return AppSources()
    root = Path(root).resolve()
    paths = []
    total = 0

    def source(name, suffix):
        nonlocal total
        if not isinstance(name,str) or not name:
            raise ValueError(f'Expected a project {suffix} file')
        path = (root/name).resolve()
        if not path.is_relative_to(root) or path.suffix.lower()!=suffix or not path.is_file():
            raise ValueError(f'Invalid project source: {name}')
        total += path.stat().st_size
        if total > 16*1024*1024:
            raise ValueError('Portable sources exceed 16 MiB')
        paths.append(path)
        value=cache.read(path) if cache else path.read_text('utf-8-sig')
        if re.search(r'</(?:script|style)\b',value,re.I):
            raise ValueError(f'Unexpected HTML closing tag in {name}')
        return value

    def sequence(key,suffix):
        names=spec.get(key,[])
        if not isinstance(names,list) or len(names)>256:
            raise ValueError(f'Expected a list of {key}')
        return '\n'.join(source(name,suffix) for name in names)

    styles=sequence('styles','.css')
    scripts=sequence('scripts','.js')
    functions=spec.get('functions',{})
    if not isinstance(functions,dict) or len(functions)>256:
        raise ValueError('Expected a map of portable functions')
    result={}
    for name,path in functions.items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}',name) or name.startswith('__'):
            raise ValueError(f'Invalid portable function name: {name}')
        body=source(path,'.js').strip()
        if not re.match(r'(?:async\s+)?function\s*(?:\w+\s*)?\(',body):
            raise ValueError(f'Expected one function expression in {path}')
        result[name]=body
    language=spec.get('language','')
    if not isinstance(language,str) or language and not re.fullmatch(r'[A-Za-z0-9-]{1,35}',language):
        raise ValueError('Invalid app language')
    names=spec.get('icons',[])
    if not isinstance(names,list) or not all(isinstance(n,str) for n in names):
        raise ValueError('Expected a list of app icon names')
    icons={}
    catalog_path=ROOT/'editor/assets/app-icons.json'
    if names:
        catalog=json.loads(cache.read(catalog_path) if cache else catalog_path.read_text('utf8'))
        for name in names:
            if name not in catalog:
                raise ValueError(f'Unknown app icon: {name}')
            icons[name]=catalog[name]
    if cache:
        for unused in cache.entries.keys()-set(paths)-{catalog_path}:
            cache.invalidate(unused)
    return AppSources(styles,scripts,result,tuple(paths),language,icons)
