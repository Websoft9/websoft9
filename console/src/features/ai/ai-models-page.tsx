import { Box, IconButton, Tooltip } from '@mui/material'
import { Settings } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiSettingsSection } from './ai-settings-section'

export function AiModelsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const navigate = useNavigate()

    return (
        <Box sx={{ width: '100%' }}>
            <PageDescriptionHeader
                actions={(
                    <Tooltip title={t('aiAssistant.pages.models.configureProviders')}>
                        <IconButton
                            aria-label={t('aiAssistant.pages.models.configureProviders')}
                            onClick={() => navigate('/settings#ai-assistant')}
                            size="small"
                            sx={{
                                border: `1px solid ${palette.border}`,
                                borderRadius: 0,
                                color: palette.subtleText,
                                height: 32,
                                width: 32,
                                '&:hover': { backgroundColor: palette.panelSoft, color: palette.text },
                            }}
                        >
                            <Settings size={15} />
                        </IconButton>
                    </Tooltip>
                )}
                description={t('aiAssistant.pages.models.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiModels.label')}
                titleColor={palette.text}
            />
            <AiSettingsSection hideHeading hideToolbar mode="models" />
        </Box>
    )
}
