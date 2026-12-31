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
                fontSize: 14.5,
                lineHeight: 1.72,
                letterSpacing: 0.005,
                minWidth: 0,
                overflowWrap: 'anywhere',
                textRendering: 'optimizeLegibility',
                wordBreak: 'break-word',
                '& > :first-child': { mt: 0 },
                '& > :last-child': { mb: 0 },
                '& p': { color: 'inherit', fontSize: 14.5, lineHeight: 1.72, m: 0, mb: 1.15 },
                '& h1, & h2, & h3, & h4, & h5, & h6': {
                    color: palette.text,
                    fontWeight: 600,
                    lineHeight: 1.4,
                    mt: 1.85,
                    mb: 0.75,
                },
                '& h1': { fontSize: 19 },
                '& h2': { fontSize: 17 },
                '& h3': { fontSize: 15.5 },
                '& h4, & h5, & h6': { fontSize: 14.5 },
                '& ul, & ol': { m: 0, mb: 1.15, pl: 2.6 },
                '& ul ul, & ul ol, & ol ul, & ol ol': { mt: 0.4, mb: 0.4, pl: 2 },
                '& li': { mb: 0.4, pl: 0.25 },
                '& li > p': { mb: 0.35 },
                '& li:last-child': { mb: 0 },
                '& li::marker': { color: palette.subtleText, fontWeight: 500 },
                '& strong': { color: palette.text, fontWeight: 600 },
                '& a': {
                    color: palette.accent,
                    textDecoration: 'underline',
                    textDecorationColor: palette.accent,
                    textDecorationThickness: '1px',
                    textUnderlineOffset: 3,
                },
                '& blockquote': {
                    backgroundColor: palette.panelSoft,
                    borderLeft: `2px solid ${palette.accent}`,
                    borderRadius: '0 4px 4px 0',
                    color: palette.subtleText,
                    m: 0,
                    mb: 1.15,
                    pl: 1.5,
                    pr: 1,
                    py: 0.5,
                },
                '& hr': { border: 0, borderTop: `1px solid ${palette.border}`, my: 1.5 },
                '& code': {
                    backgroundColor: palette.panelSoft,
                    borderRadius: '4px',
                    boxDecorationBreak: 'clone',
                    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                    fontSize: '0.86em',
                    fontWeight: 500,
                    px: 0.45,
                    py: 0.12,
                    WebkitBoxDecorationBreak: 'clone',
                    whiteSpace: 'break-word',
                },
                '& pre': {
                    backgroundColor: palette.panelSoft,
                    border: `1px solid ${palette.border}`,
                    borderRadius: '8px',
                    m: 0,
                    mb: 1.15,
                    maxWidth: '100%',
                    overflowX: 'auto',
                    p: 1.35,
                    '& code': {
                        backgroundColor: 'transparent',
                        borderRadius: 0,
                        fontSize: 12.5,
                        fontWeight: 400,
                        lineHeight: 1.65,
                        p: 0,
                        whiteSpace: 'pre',
                    },
                },
                '& table': {
                    borderCollapse: 'collapse',
                    display: 'block',
                    fontSize: 13,
                    mb: 1.15,
                    maxWidth: '100%',
                    overflowX: 'auto',
                    width: '100%',
                },
                '& th, & td': {
                    border: `1px solid ${palette.border}`,
                    px: 1,
                    py: 0.65,
                    textAlign: 'left',
                    verticalAlign: 'top',
                },
                '& th': { backgroundColor: palette.panelSoft, fontWeight: 600 },
                '& img': { maxWidth: '100%', borderRadius: '6px' },
            }}
        >
            <ReactMarkdown
                components={{
                    a: ({ node: _node, ...props }) => {
                        void _node
                        return <a {...props} rel="noopener noreferrer" target="_blank" />
                    },
                }}
                remarkPlugins={[remarkGfm]}
            >
                {text}
            </ReactMarkdown>
        </Box>
    )
}
