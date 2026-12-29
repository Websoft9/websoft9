import { Box, Button, Stack, Tab, Tabs, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { fetchAiAgents, ASK_AI_AGENT_ID } from './ai-api'
import { AiSettingsSection } from './ai-settings-section'

function localizedAgentName(agent: { id: string; name: string }) {
    return agent.id === 'opencode' ? 'OpenCode' : agent.name
}

export function AiModelsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const [searchParams, setSearchParams] = useSearchParams()
    const agentsQuery = useQuery({
        queryKey: ['ai-agents'],
        queryFn: fetchAiAgents,
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
    })
    const agents = agentsQuery.data ?? []
    const agentOptions = [
        { id: ASK_AI_AGENT_ID, name: t('aiAssistant.agentScope.askAi') },
        ...agents.map((agent) => ({ id: agent.id, name: localizedAgentName(agent) })),
    ]
    const requestedAgentId = searchParams.get('agent')?.trim() || ASK_AI_AGENT_ID
    const selectedAgentId = agentOptions.some((option) => option.id === requestedAgentId)
        ? requestedAgentId
        : ASK_AI_AGENT_ID
    const activeTab: 'models' | 'providers' =
        searchParams.get('tab') === 'providers' ? 'providers' : 'models'
    const providerFilter = searchParams.get('provider')?.trim() || null

    const updateParams = (updates: Record<string, string>) => {
        const next = new URLSearchParams(searchParams)
        Object.entries(updates).forEach(([key, value]) => next.set(key, value))
        setSearchParams(next, { replace: true })
    }
    const clearProviderFilter = () => {
        const next = new URLSearchParams(searchParams)
        next.delete('provider')
        setSearchParams(next, { replace: true })
    }

    const activeTabSx = {
        borderColor: palette.accent,
        backgroundColor: palette.accentSoft,
        color: palette.text,
        fontWeight: 600,
    }
    const inactiveTabSx = {
        borderColor: palette.border,
        backgroundColor: palette.panelBg,
        color: palette.subtleText,
        fontWeight: 500,
    }
    const scopeButtonSx = {
        borderRadius: 0,
        fontSize: 12.5,
        fontWeight: 600,
        minHeight: 30,
        px: 1.25,
        textTransform: 'none' as const,
        '&:hover': { borderColor: palette.accent, backgroundColor: palette.panelSoft },
    }

    return (
        <Box sx={{ width: '100%' }}>
            <PageDescriptionHeader
                description={t('aiAssistant.pages.models.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiModels.label')}
                titleColor={palette.text}
            />

            <Box sx={{ borderBottom: `1px solid ${palette.border}`, mb: 2 }}>
                <Tabs
                    onChange={(_, value: 'models' | 'providers') => updateParams({ tab: value })}
                    sx={{
                        minHeight: 38,
                        '& .MuiTabs-indicator': { backgroundColor: palette.accent, height: 2 },
                    }}
                    value={activeTab}
                >
                    <Tab
                        label={t('aiAssistant.pages.models.tabs.models')}
                        sx={{ fontSize: 13, minHeight: 38, px: 2, textTransform: 'none' }}
                        value="models"
                    />
                    <Tab
                        label={t('aiAssistant.pages.models.tabs.providers')}
                        sx={{ fontSize: 13, minHeight: 38, px: 2, textTransform: 'none' }}
                        value="providers"
                    />
                </Tabs>
            </Box>

            {activeTab === 'models' ? (
                <>
                    <Stack
                        direction={{ xs: 'column', md: 'row' }}
                        spacing={1.5}
                        sx={{
                            alignItems: { xs: 'flex-start', md: 'center' },
                            justifyContent: 'space-between',
                            mb: 1.5,
                        }}
                    >
                        <Stack
                            direction="row"
                            spacing={0.75}
                            sx={{ alignItems: 'center', flexWrap: 'wrap', gap: 0.75 }}
                        >
                            <Typography sx={{ color: palette.subtleText, fontSize: 12, fontWeight: 600 }}>
                                {t('aiAssistant.agentScope.label')}
                            </Typography>
                            {agentOptions.map((option) => {
                                const active = option.id === selectedAgentId
                                return (
                                    <Button
                                        key={option.id}
                                        onClick={() => updateParams({ tab: 'models', agent: option.id })}
                                        size="small"
                                        sx={{
                                            ...(active ? activeTabSx : inactiveTabSx),
                                            ...scopeButtonSx,
                                        }}
                                        variant="outlined"
                                    >
                                        {option.name}
                                    </Button>
                                )
                            })}
                        </Stack>
                        <Typography sx={{ color: palette.subtleText, fontSize: 12.5 }}>
                            {t('aiAssistant.pages.models.modelsHelper')}
                        </Typography>
                    </Stack>
                    <AiSettingsSection
                        agentId={selectedAgentId}
                        hideHeading
                        mode="models"
                        onClearProviderFilter={clearProviderFilter}
                        onManageProviders={() => updateParams({ tab: 'providers' })}
                        providerFilter={providerFilter}
                    />
                </>
            ) : (
                <>
                    <Typography sx={{ color: palette.subtleText, fontSize: 12.5, mb: 1.5 }}>
                        {t('aiAssistant.pages.models.providersHelper')}
                    </Typography>
                    <AiSettingsSection
                        hideHeading
                        mode="providers"
                        onViewModels={(providerId) =>
                            updateParams({ tab: 'models', provider: providerId })
                        }
                    />
                </>
            )}
        </Box>
    )
}
