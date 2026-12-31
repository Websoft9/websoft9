import type { AiUploadAttachment } from './ai-api'

export const MAX_ATTACHMENT_COUNT = 5
export const MAX_ATTACHMENT_TOTAL_BYTES = 20 * 1024 * 1024

const MIME_BY_EXTENSION: Record<string, string> = {
    png: 'image/png',
    jpg: 'image/jpeg',
    jpeg: 'image/jpeg',
    gif: 'image/gif',
    webp: 'image/webp',
    pdf: 'application/pdf',
    txt: 'text/plain',
    md: 'text/markdown',
    markdown: 'text/markdown',
    csv: 'text/csv',
    json: 'application/json',
    log: 'text/plain',
    yaml: 'text/yaml',
    yml: 'text/yaml',
    xml: 'application/xml',
    html: 'text/html',
    htm: 'text/html',
    css: 'text/css',
    js: 'text/javascript',
    mjs: 'text/javascript',
    ts: 'text/plain',
    tsx: 'text/plain',
    jsx: 'text/plain',
    py: 'text/plain',
    sh: 'text/x-shellscript',
    sql: 'text/plain',
    ini: 'text/plain',
    conf: 'text/plain',
    toml: 'text/plain',
    env: 'text/plain',
}

const SUPPORTED_BINARY_MIME = new Set([
    'image/png',
    'image/jpeg',
    'image/gif',
    'image/webp',
    'application/pdf',
])

const SUPPORTED_TEXT_MIME = new Set([
    'application/json',
    'application/xml',
    'application/javascript',
    'application/x-yaml',
    'application/yaml',
    'application/x-sh',
    'text/x-shellscript',
])

export const ATTACHMENT_ACCEPT = [
    '.png',
    '.jpg',
    '.jpeg',
    '.gif',
    '.webp',
    '.pdf',
    '.txt',
    '.md',
    '.markdown',
    '.csv',
    '.json',
    '.log',
    '.yaml',
    '.yml',
    '.xml',
    '.html',
    '.htm',
    '.css',
    '.js',
    '.mjs',
    '.ts',
    '.tsx',
    '.jsx',
    '.py',
    '.sh',
    '.sql',
    '.ini',
    '.conf',
    '.toml',
    '.env',
].join(',')

export function resolveAttachmentMime(file: File): string {
    const declared = (file.type || '').toLowerCase().trim()
    if (declared && declared !== 'application/octet-stream') {
        return declared
    }
    const extension = file.name.toLowerCase().split('.').pop() ?? ''
    return MIME_BY_EXTENSION[extension] ?? ''
}

export function isSupportedAttachment(file: File): boolean {
    const mime = resolveAttachmentMime(file)
    if (!mime) {
        return false
    }
    return SUPPORTED_BINARY_MIME.has(mime) || SUPPORTED_TEXT_MIME.has(mime) || mime.startsWith('text/')
}

export function readAttachmentFile(file: File): Promise<AiUploadAttachment> {
    const mime = resolveAttachmentMime(file)
    return new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onerror = () => reject(reader.error ?? new Error('Unable to read file'))
        reader.onload = () => {
            const result = typeof reader.result === 'string' ? reader.result : ''
            const separator = result.indexOf(',')
            if (!result.startsWith('data:') || separator < 0) {
                reject(new Error('Invalid file data'))
                return
            }
            const id =
                typeof crypto !== 'undefined' && 'randomUUID' in crypto
                    ? crypto.randomUUID()
                    : `${Date.now()}-${Math.random().toString(16).slice(2)}`
            resolve({
                id,
                name: file.name,
                mime,
                size: file.size,
                uri: `data:${mime};base64,${result.slice(separator + 1)}`,
            })
        }
        reader.readAsDataURL(file)
    })
}
