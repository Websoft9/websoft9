import { Box } from '@mui/material'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import type { SurfacePalette } from '../../shared/design-system/surface-theme'

type AiMarkdownProps = {
    text: string
    palette: SurfacePalette
}

export function AiMarkdown({ text, palette }: AiMarkdownProps) {
    return (
        <Box
            sx={{
                color: palette.text,
                fontSize: 14,
                lineHeight: 1.8,
                minWidth: 0,
                overflowWrap: 'anywhere',
                wordBreak: 'break-word',
                '& > :first-of-type': { mt: 0 },
                '& > :last-child': { mb: 0 },
                '& p': { color: 'inherit', fontSize: 14, lineHeight: 1.8, m: 0, mb: 1.25 },
                '& h1, & h2, & h3, & h4, & h5, & h6': {
                    color: palette.text,
                    fontWeight: 700,
                    lineHeight: 1.4,
                    mt: 2,
                    mb: 1,
                },
                '& h1': { fontSize: 20 },
                '& h2': { fontSize: 17 },
                '& h3': { fontSize: 15.5 },
                '& h4, & h5, & h6': { fontSize: 14 },
                '& ul, & ol': { m: 0, mb: 1.25, pl: 3 },
                '& li': { mb: 0.5 },
                '& li > p': { mb: 0.5 },
                '& li:last-child': { mb: 0 },
                '& strong': { color: palette.text, fontWeight: 700 },
                '& a': { color: palette.accent, textDecoration: 'underline', textUnderlineOffset: 2 },
                '& blockquote': {
                    borderLeft: `3px solid ${palette.borderStrong}`,
                    color: palette.subtleText,
                    m: 0,
                    mb: 1.25,
                    pl: 1.5,
                    py: 0.25,
                },
                '& hr': { border: 0, borderTop: `1px solid ${palette.border}`, my: 1.5 },
                '& code': {
                    backgroundColor: palette.panelSoft,
                    border: `1px solid ${palette.border}`,
                    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    fontSize: '0.9em',
                    px: 0.6,
                    py: 0.15,
                    whiteSpace: 'break-word',
                },
                '& pre': {
                    backgroundColor: palette.panelSoft,
                    border: `1px solid ${palette.border}`,
                    m: 0,
                    mb: 1.25,
                    maxWidth: '100%',
                    overflowX: 'auto',
                    p: 1.5,
                    '& code': {
                        backgroundColor: 'transparent',
                        border: 0,
                        fontSize: 13,
                        lineHeight: 1.65,
                        p: 0,
                        whiteSpace: 'pre',
                    },
                },
                '& table': {
                    borderCollapse: 'collapse',
                    display: 'block',
                    fontSize: 13,
                    mb: 1.25,
                    maxWidth: '100%',
                    overflowX: 'auto',
                    width: '100%',
                },
                '& th, & td': {
                    border: `1px solid ${palette.border}`,
                    px: 1,
                    py: 0.75,
                    textAlign: 'left',
                },
                '& th': { backgroundColor: palette.panelSoft, fontWeight: 600 },
                '& img': { maxWidth: '100%' },
            }}
        >
            <ReactMarkdown
                components={{
                    a: ({ node: _node, ...props }) => (
                        <a {...props} rel="noopener noreferrer" target="_blank" />
                    ),
                }}
                remarkPlugins={[remarkGfm]}
            >
                {text}
            </ReactMarkdown>
        </Box>
    )
}
