import { Box } from '@mui/material'
import { useTranslation } from 'react-i18next'

import { useAppColorMode } from '../../app/providers/color-mode'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'

export function AiAssistantPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')

    return (
        <Box
            sx={{
                backgroundColor: palette.panelBg,
                color: palette.text,
                display: 'flex',
                flexDirection: 'column',
                height: '100%',
                minHeight: 0,
                overflow: 'hidden',
            }}
        >
            <Box
                sx={{
                    borderBottom: `1px solid ${palette.border}`,
                    flexShrink: 0,
                    px: { xs: 2, md: 3 },
                    pt: { xs: 1.25, md: 1.5 },
                    pb: 1.25,
                }}
            >
                <PageDescriptionHeader
                    description={t('aiAssistant.subtitle')}
                    descriptionColor={palette.subtleText}
                    sx={{ mt: 0, pt: 0, mb: 0 }}
                    title={t('aiAssistant.title')}
                    titleColor={palette.text}
                />
            </Box>
            <Box sx={{ flex: 1, minHeight: 0, overflow: 'hidden' }}>
                <AiChat scope="global" />
            </Box>
        </Box>
    )
}
