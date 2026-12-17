import { EditorView, keymap } from '@codemirror/view'
import CodeMirror from '@uiw/react-codemirror'
import { useEffect, useMemo, useRef } from 'react'

import { codeMirrorLanguageExtensions } from '../../shared/code-editor-language'

type FileCodeEditorProps = {
    path: string
    value: string
    isDarkMode: boolean
    onChange: (value: string) => void
    onSave: () => void
}

export default function FileCodeEditor({ path, value, isDarkMode, onChange, onSave }: FileCodeEditorProps) {
    const saveRef = useRef(onSave)
    useEffect(() => { saveRef.current = onSave }, [onSave])

    const extensions = useMemo(() => {
        const saveKeymap = keymap.of([{ key: 'Mod-s', preventDefault: true, run: () => { saveRef.current(); return true } }])
        const theme = EditorView.theme({
            '&': { fontSize: '13.5px', height: '100%' },
            '.cm-scroller': {
                fontFamily: "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace",
                lineHeight: '1.55',
            },
            '.cm-gutters': isDarkMode
                ? { backgroundColor: 'rgba(13, 17, 23, 0.9)', borderRight: '1px solid rgba(255,255,255,0.06)' }
                : { backgroundColor: '#f8fafc', borderRight: '1px solid #e2e8f0' },
        })
        return [saveKeymap, theme, EditorView.lineWrapping, ...codeMirrorLanguageExtensions(path)]
    }, [path, isDarkMode])

    return (
        <CodeMirror
            value={value}
            height="100%"
            style={{ height: '100%' }}
            theme={isDarkMode ? 'dark' : 'light'}
            extensions={extensions}
            onChange={onChange}
            basicSetup={{
                lineNumbers: true,
                foldGutter: true,
                highlightActiveLine: true,
                highlightActiveLineGutter: true,
                bracketMatching: true,
                closeBrackets: true,
                autocompletion: false,
                searchKeymap: true,
            }}
        />
    )
}
