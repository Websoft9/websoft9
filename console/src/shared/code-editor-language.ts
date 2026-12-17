import { json as jsonLanguage } from '@codemirror/lang-json'
import { yaml as yamlLanguage } from '@codemirror/lang-yaml'
import { StreamLanguage } from '@codemirror/language'
import { css as cssMode } from '@codemirror/legacy-modes/mode/css'
import { dockerFile as dockerFileMode } from '@codemirror/legacy-modes/mode/dockerfile'
import { go as goMode } from '@codemirror/legacy-modes/mode/go'
import { javascript as javascriptMode, typescript as typescriptMode } from '@codemirror/legacy-modes/mode/javascript'
import { nginx as nginxMode } from '@codemirror/legacy-modes/mode/nginx'
import { properties as propertiesMode } from '@codemirror/legacy-modes/mode/properties'
import { python as pythonMode } from '@codemirror/legacy-modes/mode/python'
import { shell as shellMode } from '@codemirror/legacy-modes/mode/shell'
import { standardSQL } from '@codemirror/legacy-modes/mode/sql'
import { toml as tomlMode } from '@codemirror/legacy-modes/mode/toml'
import { xml as xmlMode } from '@codemirror/legacy-modes/mode/xml'
import type { Extension } from '@codemirror/state'

export type CodeEditorLanguage =
    | 'yaml'
    | 'json'
    | 'dockerfile'
    | 'shell'
    | 'properties'
    | 'nginx'
    | 'toml'
    | 'python'
    | 'javascript'
    | 'typescript'
    | 'sql'
    | 'css'
    | 'xml'
    | 'go'

function legacyLanguage(mode: unknown): Extension {
    // Legacy modes ship their own copy of @codemirror/streamparser types.
    return StreamLanguage.define(mode as Parameters<typeof StreamLanguage.define>[0])
}

function baseFileName(path: string): string {
    const normalized = path.replace(/\\/g, '/').toLowerCase()
    return normalized.split('/').pop() ?? normalized
}

export function detectCodeEditorLanguage(path: string): CodeEditorLanguage | null {
    const normalizedPath = path.replace(/\\/g, '/').toLowerCase()
    const name = baseFileName(path)

    if (/\.ya?ml$/.test(name)) return 'yaml'
    if (/\.(json|jsonc)$/.test(name)) return 'json'
    if (
        name === 'dockerfile'
        || name.startsWith('dockerfile.')
        || name === 'containerfile'
        || name.endsWith('.dockerfile')
    ) {
        return 'dockerfile'
    }
    if (name === '.env' || name.startsWith('.env.') || /\.(env|ini|conf|cnf|cfg|properties)$/.test(name)) {
        if (/(^|[._-])nginx([._-]|$)/.test(name) || normalizedPath.includes('/nginx/')) {
            return 'nginx'
        }
        return 'properties'
    }
    if (/\.(sh|bash|zsh)$/.test(name)) return 'shell'
    if (/\.toml$/.test(name)) return 'toml'
    if (/\.py$/.test(name)) return 'python'
    if (/\.(js|mjs|cjs|jsx)$/.test(name)) return 'javascript'
    if (/\.(ts|tsx)$/.test(name)) return 'typescript'
    if (/\.sql$/.test(name)) return 'sql'
    if (/\.css$/.test(name)) return 'css'
    if (/\.(xml|svg)$/.test(name)) return 'xml'
    if (/\.go$/.test(name)) return 'go'

    return null
}

export function isJsonCodeEditorPath(path: string): boolean {
    return detectCodeEditorLanguage(path) === 'json'
}

export function formatCodeEditorContent(path: string, content: string): string {
    if (!isJsonCodeEditorPath(path) || !content.trim()) return content
    try {
        const parsed: unknown = JSON.parse(content)
        const trailingNewline = content.endsWith('\n') ? '\n' : ''
        return `${JSON.stringify(parsed, null, 2)}${trailingNewline}`
    } catch {
        return content
    }
}

export function codeMirrorLanguageExtensions(path: string): Extension[] {
    switch (detectCodeEditorLanguage(path)) {
        case 'yaml':
            return [yamlLanguage()]
        case 'json':
            return [jsonLanguage()]
        case 'dockerfile':
            return [legacyLanguage(dockerFileMode)]
        case 'shell':
            return [legacyLanguage(shellMode)]
        case 'properties':
            return [legacyLanguage(propertiesMode)]
        case 'nginx':
            return [legacyLanguage(nginxMode)]
        case 'toml':
            return [legacyLanguage(tomlMode)]
        case 'python':
            return [legacyLanguage(pythonMode)]
        case 'javascript':
            return [legacyLanguage(javascriptMode)]
        case 'typescript':
            return [legacyLanguage(typescriptMode)]
        case 'sql':
            return [legacyLanguage(standardSQL)]
        case 'css':
            return [legacyLanguage(cssMode)]
        case 'xml':
            return [legacyLanguage(xmlMode)]
        case 'go':
            return [legacyLanguage(goMode)]
        default:
            return []
    }
}
