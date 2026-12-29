import { Alert, Box, Button, CircularProgress, Menu, MenuItem, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Check, ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useSearchParams } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import { AiChat } from './ai-chat'
import { fetchAiAgents, type AiAgent } from './ai-api'
import type { AiPageContext } from './ai-page-context'

function localizedAgentName(agent: AiAgent) {
    return agent.id === 'opencode' ? 'OpenCode' : agent.name
}

export function AiAgentsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const agentsQuery = useQuery({
        queryKey: ['ai-agents'],
        queryFn: fetchAiAgents,
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
        refetchInterval: (query) => {
            const data = query.state.data
            if (!data) {
                return false
            }
            return data.length === 0 && query.state.dataUpdateCount < 8 ? 1000 : false
        },
    })
    const [searchParams, setSearchParams] = useSearchParams()
    const location = useLocation()
    const locationState = location.state as { aiPageContext?: AiPageContext } | null
    const pageContext = locationState?.aiPageContext ?? null
    const initialSessionId = searchParams.get('session')?.trim() || undefined
    const initialPrompt = searchParams.get('prompt')?.trim() || null
    const [agentMenuAnchor, setAgentMenuAnchor] = useState<HTMLElement | null>(null)
    const agents = agentsQuery.data ?? []
    const requestedAgentId = searchParams.get('agent')?.trim() || ''
    const selectedAgent = agents.find((agent) => agent.id === requestedAgentId) ?? agents[0] ?? null

    const handleSelectAgent = (agentId: string) => {
        if (!selectedAgent || agentId === selectedAgent.id) {
            setAgentMenuAnchor(null)
            return
        }
        const nextParams = new URLSearchParams(searchParams)
        nextParams.set('agent', agentId)
        nextParams.delete('session')
        nextParams.delete('prompt')
        setSearchParams(nextParams, { replace: true })
        setAgentMenuAnchor(null)
    }

    const clearInitialPrompt = () => {
        if (!searchParams.has('prompt')) {
            return
        }
        const nextParams = new URLSearchParams(searchParams)
        nextParams.delete('prompt')
        setSearchParams(nextParams, { replace: true })
    }

    return (
        <Box
            sx={{
                display: 'flex',
                flexDirection: 'column',
                height: '100%',
                minHeight: 0,
                width: '100%',
            }}
        >
            <Box
                sx={{
                    borderBottom: `1px solid ${palette.border}`,
                    flexShrink: 0,
                    pb: 1.25,
                    pt: { xs: 1.25, md: 1.5 },
                    px: { xs: 2, md: 3 },
                }}
            >
                <PageDescriptionHeader
                    actions={selectedAgent ? (
                        <Button
                            aria-expanded={Boolean(agentMenuAnchor)}
                            aria-haspopup="listbox"
                            endIcon={<ChevronDown size={14} />}
                            onClick={(event) => setAgentMenuAnchor(event.currentTarget)}
                            size="small"
                            sx={{
                                backgroundColor: palette.panelBg,
                                borderColor: palette.border,
                                borderRadius: 0,
                                color: palette.text,
                                fontSize: 12.5,
                                fontWeight: 600,
                                minHeight: 32,
                                px: 1.25,
                                textTransform: 'none',
                                '&:hover': { backgroundColor: palette.panelSoft, borderColor: palette.accent },
                            }}
                            variant="outlined"
                        >
                            {localizedAgentName(selectedAgent)}
                        </Button>
                    ) : undefined}
                    description={t('aiAssistant.pages.agents.description')}
                    descriptionColor={palette.subtleText}
                    sx={{ flexShrink: 0, mb: 0, mt: 0, pt: 0 }}
                    title={t('nav.aiAgents.label')}
                    titleColor={palette.text}
                />
            </Box>

            {agentsQuery.isLoading || (agentsQuery.isFetching && agents.length === 0) ? (
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', px: { xs: 2, md: 3 }, py: 2 }}>
                    <CircularProgress size={16} sx={{ color: palette.subtleText }} />
                    <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                        {t('aiAssistant.pages.agents.loading')}
                    </Typography>
                </Stack>
            ) : agentsQuery.isError ? (
                <Alert severity="warning" variant="outlined" sx={{ borderColor: palette.borderStrong, color: palette.text, mx: { xs: 2, md: 3 }, my: 2 }}>
                    {t('aiAssistant.pages.agents.error')}
                </Alert>
            ) : !selectedAgent ? (
                <Typography sx={{ color: palette.subtleText, fontSize: 13, px: { xs: 2, md: 3 }, py: 2 }}>
                    {t('aiAssistant.pages.agents.empty')}
                </Typography>
            ) : (
                <Box
                    sx={{
                        display: 'flex',
                        flex: 1,
                        minHeight: 0,
                        minWidth: 0,
                        overflow: 'hidden',
                        width: '100%',
                    }}
                >
                    <AiChat
                        agentId={selectedAgent.id}
                        initialInput={initialPrompt}
                        initialSessionId={initialSessionId}
                        key={selectedAgent.id}
                        onInitialInputApplied={clearInitialPrompt}
                        pageContext={pageContext}
                    />
                </Box>
            )}

            <Menu
                anchorEl={agentMenuAnchor}
                anchorOrigin={{ horizontal: 'right', vertical: 'bottom' }}
                onClose={() => setAgentMenuAnchor(null)}
                open={Boolean(agentMenuAnchor)}
                slotProps={{
                    paper: {
                        sx: {
                            backgroundColor: palette.panelBg,
                            border: `1px solid ${palette.borderStrong}`,
                            borderRadius: 0,
                            boxShadow:
                                colorMode === 'dark'
                                    ? '0 16px 36px rgba(2, 6, 23, 0.36)'
                                    : '0 12px 28px rgba(15, 23, 42, 0.12)',
                            color: palette.text,
                            minWidth: 180,
                        },
                    },
                }}
                transformOrigin={{ horizontal: 'right', vertical: 'top' }}
            >
                {agents.map((agent) => {
                    const active = agent.id === selectedAgent?.id
                    return (
                        <MenuItem
                            key={agent.id}
                            onClick={() => handleSelectAgent(agent.id)}
                            selected={active}
                            sx={{
                                borderRadius: 0,
                                color: palette.text,
                                fontSize: 13,
                                gap: 1,
                                minHeight: 34,
                                '&:hover': { backgroundColor: palette.panelSoft },
                                '&.Mui-selected': {
                                    backgroundColor: palette.accentSoft,
                                    '&:hover': { backgroundColor: palette.accentSoft },
                                },
                            }}
                        >
                            <Typography sx={{ color: 'inherit', flex: 1, fontSize: 13 }}>
                                {localizedAgentName(agent)}
                            </Typography>
                            {active ? <Check size={14} style={{ color: palette.accent }} /> : null}
                        </MenuItem>
                    )
                })}
            </Menu>
        </Box>
    )
}
