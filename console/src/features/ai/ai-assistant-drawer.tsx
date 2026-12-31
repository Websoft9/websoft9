import { Box, Drawer } from '@mui/material'
import { useEffect, useState } from 'react'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'
import type { AiPageContext } from './ai-page-context'

type AiAssistantDrawerProps = {
    open: boolean
    onClose: () => void
    pageContext?: AiPageContext | null
    initialInput?: string | null
    onInitialInputApplied?: () => void
}

export function AiAssistantDrawer({
    open,
    onClose,
    pageContext = null,
    initialInput = null,
    onInitialInputApplied,
}: AiAssistantDrawerProps) {
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const [fullscreen, setFullscreen] = useState(false)

    useEffect(() => {
        if (!open) {
            setFullscreen(false)
        }
    }, [open])

    const closeDrawer = () => {
        setFullscreen(false)
        onClose()
    }

    return (
        <Drawer
            ModalProps={{ sx: { zIndex: 1700 } }}
            anchor="right"
            keepMounted
            onClose={closeDrawer}
            open={open}
            slotProps={{
                paper: {
                    sx: {
                        backgroundColor: palette.panelBg,
                        border: fullscreen ? `1px solid ${palette.borderStrong}` : 'none',
                        borderLeft: `1px solid ${palette.borderStrong}`,
                        borderRadius: 0,
                        bottom: fullscreen ? { xs: 8, sm: 16 } : 0,
                        boxShadow:
                            colorMode === 'dark'
                                ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                : '0 16px 40px rgba(15, 23, 42, 0.16)',
                        color: palette.text,
                        display: 'flex',
                        flexDirection: 'column',
                        height: fullscreen ? 'auto' : '100%',
                        maxWidth: fullscreen ? 'none' : '100%',
                        right: fullscreen ? { xs: 8, sm: 16 } : 0,
                        top: fullscreen ? { xs: 8, sm: 16 } : 0,
                        transition: 'width 180ms ease, top 180ms ease, right 180ms ease, bottom 180ms ease',
                        width: fullscreen
                            ? { xs: 'calc(100vw - 16px)', sm: 'calc(100vw - 32px)' }
                            : { sm: 460, xs: '100%' },
                    },
                },
            }}
        >
            <Box sx={{ flex: 1, minHeight: 0 }}>
                <AiChat
                    compact={!fullscreen}
                    fullscreen={fullscreen}
                    initialInput={initialInput}
                    onClose={closeDrawer}
                    onInitialInputApplied={onInitialInputApplied}
                    onToggleFullscreen={() => setFullscreen((current) => !current)}
                    overlayScope="viewport"
                    pageContext={pageContext}
                />
            </Box>
        </Drawer>
    )
}
