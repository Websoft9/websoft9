import { expect, test } from '@playwright/test'

import { detectCodeEditorLanguage, formatCodeEditorContent } from '../../src/shared/code-editor-language'

for (const [path, expected] of [
    ['docker-compose.yml', 'yaml'],
    ['compose.override.yaml', 'yaml'],
    ['variables.json', 'json'],
    ['.env', 'properties'],
    ['.env.example', 'properties'],
    ['config.ini', 'properties'],
    ['nginx.conf', 'nginx'],
    ['conf.d/nginx-proxy.conf', 'nginx'],
    ['Dockerfile', 'dockerfile'],
    ['docker/entrypoint.sh', 'shell'],
    ['pyproject.toml', 'toml'],
    ['scripts/init.py', 'python'],
    ['scripts/setup.js', 'javascript'],
    ['src/main.ts', 'typescript'],
    ['scripts/init.sql', 'sql'],
    ['styles/app.css', 'css'],
    ['data/config.xml', 'xml'],
    ['src/main.go', 'go'],
    ['README.md', null],
] as const) {
    test(`${path} uses ${expected ?? 'plain text'}`, () => {
        expect(detectCodeEditorLanguage(path)).toBe(expected)
    })
}

test('minified JSON is formatted for the editor', () => {
    expect(formatCodeEditorContent('variables.json', '{"name":"graylog","release":true}'))
        .toBe('{\n  "name": "graylog",\n  "release": true\n}')
})

test('invalid JSON and non-JSON files are left unchanged', () => {
    expect(formatCodeEditorContent('variables.json', '{invalid')).toBe('{invalid')
    expect(formatCodeEditorContent('docker-compose.yml', 'services: {}')).toBe('services: {}')
})
