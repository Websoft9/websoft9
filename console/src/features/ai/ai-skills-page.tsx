import {
    Alert,
    Box,
    Button,
    CircularProgress,
    Stack,
    Switch,
    TextField,
    Typography,
} from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Search, Sparkles } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { useAppColorMode } from '../../app/providers/color-mode'
import { getSurfaceFieldSx } from '../../shared/design-system/form-field-sx'
import { PageDescriptionHeader } from '../../shared/design-system/page-description-header'
import { getSurfacePalette } from '../../shared/design-system/surface-theme'
import {
    AiApiError,
    ASK_AI_AGENT_ID,
    aiErrorMessageKey,
    fetchAiAgents,
    fetchAiSkills,
    updateAiSkillVisibility,
    type AiAgent,
    type AiSkill,
} from './ai-api'

const SKILL_TEXT_KEYS: Record<string, { name: string; description: string }> = {
    websoft9: {
        name: 'aiAssistant.pages.skills.websoft9Name',
        description: 'aiAssistant.pages.skills.websoft9Description',
    },
    appstore: {
        name: 'aiAssistant.pages.skills.appstoreName',
        description: 'aiAssistant.pages.skills.appstoreDescription',
    },
    'app-install': {
        name: 'aiAssistant.pages.skills.appInstallName',
        description: 'aiAssistant.pages.skills.appInstallDescription',
    },
    myapps: {
        name: 'aiAssistant.pages.skills.myappsName',
        description: 'aiAssistant.pages.skills.myappsDescription',
    },
    'app-access': {
        name: 'aiAssistant.pages.skills.appAccessName',
        description: 'aiAssistant.pages.skills.appAccessDescription',
    },
}

const SKILL_EXAMPLE_KEYS: Record<string, string[]> = {
    websoft9: [
        'aiAssistant.suggestions.globalStatus',
        'aiAssistant.suggestions.globalServices',
    ],
    appstore: [
        'aiAssistant.suggestions.compareApps',
        'aiAssistant.suggestions.searchEcommerce',
    ],
    'app-install': [
        'aiAssistant.suggestions.installChoice',
        'aiAssistant.suggestions.installProgress',
    ],
    myapps: [
        'aiAssistant.suggestions.manageAppsData',
        'aiAssistant.suggestions.globalAttention',
    ],
    'app-access': [
        'aiAssistant.suggestions.manageAccess',
        'aiAssistant.suggestions.manageDomains',
    ],
}

function localizedSkill(skill: AiSkill, t: (key: string) => string) {
    const keys = SKILL_TEXT_KEYS[skill.id]
    if (!keys) {
        return { name: skill.name, description: skill.description }
    }
    return { name: t(keys.name), description: t(keys.description) }
}

function localizedAgentName(agent: AiAgent) {
    return agent.id === 'opencode' ? 'OpenCode' : agent.name
}

export function AiSkillsPage() {
    const { t } = useTranslation('shell')
    const { colorMode } = useAppColorMode()
    const palette = getSurfacePalette(colorMode === 'dark')
    const fieldSx = getSurfaceFieldSx(palette, { borderRadius: 0, minHeight: 34 })
    const queryClient = useQueryClient()
    const navigate = useNavigate()
    const [searchParams, setSearchParams] = useSearchParams()
    const [search, setSearch] = useState('')
    const [pendingSkillIds, setPendingSkillIds] = useState<string[]>([])
    const [feedback, setFeedback] = useState<string | null>(null)

    const agentsQuery = useQuery({
        queryKey: ['ai-agents'],
        queryFn: fetchAiAgents,
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
    })
    const agents = agentsQuery.data ?? []
    const agentOptions = useMemo(
        () => [
            { id: ASK_AI_AGENT_ID, name: t('aiAssistant.agentScope.askAi') },
            ...agents.map((agent) => ({ id: agent.id, name: localizedAgentName(agent) })),
        ],
        [agents, t],
    )
    const requestedAgentId = searchParams.get('agent')?.trim() || ASK_AI_AGENT_ID
    const selectedAgentId = agentOptions.some((option) => option.id === requestedAgentId)
        ? requestedAgentId
        : ASK_AI_AGENT_ID
    const selectedAgentName =
        agentOptions.find((option) => option.id === selectedAgentId)?.name ??
        t('aiAssistant.agentScope.askAi')

    const skillsQuery = useQuery({
        queryKey: ['ai-skills', selectedAgentId],
        queryFn: () => fetchAiSkills(selectedAgentId),
        retry: 2,
        retryDelay: 800,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
    })
    const skills = skillsQuery.data ?? []
    const filteredSkills = useMemo(() => {
        const keyword = search.trim().toLowerCase()
        if (!keyword) {
            return skills
        }
        return skills.filter((skill) => {
            const text = localizedSkill(skill, t)
            return (
                text.name.toLowerCase().includes(keyword) ||
                text.description.toLowerCase().includes(keyword) ||
                skill.id.toLowerCase().includes(keyword)
            )
        })
    }, [search, skills, t])

    const updateAgentParam = (agentId: string) => {
        const next = new URLSearchParams(searchParams)
        next.set('agent', agentId)
        setSearchParams(next, { replace: true })
    }

    const handleToggleSkill = useCallback(
        async (skill: AiSkill, enabled: boolean) => {
            setPendingSkillIds((previous) =>
                previous.includes(skill.id) ? previous : [...previous, skill.id],
            )
            setFeedback(null)
            const queryKey = ['ai-skills', selectedAgentId] as const
            queryClient.setQueryData<AiSkill[]>(queryKey, (previous) =>
                previous
                    ? previous.map((item) =>
                        item.id === skill.id ? { ...item, enabled } : item,
                    )
                    : previous,
            )
            try {
                const payload = await updateAiSkillVisibility({
                    agent_id: selectedAgentId,
                    skill_id: skill.id,
                    enabled,
                })
                queryClient.setQueryData(queryKey, payload)
                void queryClient.invalidateQueries({ queryKey: ['ai-agents'] })
            } catch (error) {
                setFeedback(
                    t(
                        error instanceof AiApiError
                            ? aiErrorMessageKey(error.code)
                            : 'aiAssistant.errors.generic',
                    ),
                )
                void queryClient.invalidateQueries({ queryKey })
            } finally {
                setPendingSkillIds((previous) => previous.filter((id) => id !== skill.id))
            }
        },
        [queryClient, selectedAgentId, t],
    )

    const openChatPrompt = useCallback(
        (prompt: string) => {
            if (selectedAgentId === ASK_AI_AGENT_ID) {
                window.dispatchEvent(
                    new CustomEvent('websoft9:open-ai-assistant', { detail: { prompt } }),
                )
                return
            }
            navigate(
                `/ai/agents?agent=${encodeURIComponent(selectedAgentId)}&prompt=${encodeURIComponent(prompt)}`,
            )
        },
        [navigate, selectedAgentId],
    )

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
                actions={(
                    <Button
                        disabled
                        size="small"
                        startIcon={<Plus size={14} />}
                        sx={{
                            borderColor: palette.border,
                            borderRadius: 0,
                            color: palette.subtleText,
                            fontSize: 12.5,
                            fontWeight: 600,
                            minHeight: 32,
                            px: 1.25,
                            textTransform: 'none',
                        }}
                        variant="outlined"
                    >
                        {t('aiAssistant.pages.skills.createSkill')}
                    </Button>
                )}
                description={t('aiAssistant.pages.skills.description')}
                descriptionColor={palette.subtleText}
                title={t('nav.aiSkills.label')}
                titleColor={palette.text}
            />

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
                                onClick={() => updateAgentParam(option.id)}
                                size="small"
                                sx={{
                                    ...scopeButtonSx,
                                    backgroundColor: active ? palette.accentSoft : palette.panelBg,
                                    borderColor: active ? palette.accent : palette.border,
                                    color: active ? palette.text : palette.subtleText,
                                }}
                                variant="outlined"
                            >
                                {option.name}
                            </Button>
                        )
                    })}
                </Stack>
                <TextField
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder={t('aiAssistant.pages.skills.searchPlaceholder')}
                    size="small"
                    sx={{ ...fieldSx, width: { xs: '100%', md: 280 } }}
                    slotProps={{
                        input: {
                            startAdornment: (
                                <Search
                                    size={15}
                                    style={{ color: palette.subtleText, marginRight: 8 }}
                                />
                            ),
                        },
                    }}
                    value={search}
                />
            </Stack>

            <Box
                sx={{
                    backgroundColor: palette.panelSoft,
                    border: `1px solid ${palette.border}`,
                    display: 'flex',
                    gap: 1.5,
                    mb: 2,
                    p: 2,
                }}
            >
                <Box
                    sx={{
                        alignItems: 'center',
                        backgroundColor: palette.accentSoft,
                        border: `1px solid ${palette.border}`,
                        color: palette.accent,
                        display: 'flex',
                        flexShrink: 0,
                        height: 30,
                        justifyContent: 'center',
                        width: 30,
                    }}
                >
                    <Sparkles size={15} />
                </Box>
                <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ color: palette.text, fontSize: 13.5, fontWeight: 600 }}>
                        {t('aiAssistant.pages.skills.useTitle')}
                    </Typography>
                    <Typography sx={{ color: palette.subtleText, fontSize: 12.5, lineHeight: 1.7, mt: 0.5 }}>
                        {t('aiAssistant.pages.skills.useDescription', { agent: selectedAgentName })}
                    </Typography>
                </Box>
            </Box>

            {feedback ? (
                <Alert
                    severity="warning"
                    sx={{ borderColor: palette.borderStrong, color: palette.text, mb: 1.5 }}
                    variant="outlined"
                >
                    {feedback}
                </Alert>
            ) : null}

            {skillsQuery.isLoading ? (
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center', py: 2 }}>
                    <CircularProgress size={16} sx={{ color: palette.subtleText }} />
                    <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                        {t('aiAssistant.pages.skills.loading')}
                    </Typography>
                </Stack>
            ) : skillsQuery.isError ? (
                <Alert severity="warning" variant="outlined" sx={{ borderColor: palette.borderStrong, color: palette.text }}>
                    {t('aiAssistant.pages.skills.error')}
                </Alert>
            ) : filteredSkills.length === 0 ? (
                <Typography sx={{ color: palette.subtleText, fontSize: 13 }}>
                    {skills.length === 0
                        ? t('aiAssistant.pages.skills.empty')
                        : t('aiAssistant.pages.skills.noResults')}
                </Typography>
            ) : (
                <Box
                    sx={{
                        display: 'grid',
                        gap: 1.5,
                        gridTemplateColumns: {
                            xs: '1fr',
                            md: 'repeat(2, minmax(0, 1fr))',
                            xl: 'repeat(3, minmax(0, 1fr))',
                        },
                    }}
                >
                    {filteredSkills.map((skill) => {
                        const text = localizedSkill(skill, t)
                        const pending = pendingSkillIds.includes(skill.id)
                        const exampleKeys = SKILL_EXAMPLE_KEYS[skill.id] ?? []
                        return (
                            <Box
                                key={skill.id}
                                sx={{
                                    backgroundColor: palette.panelBg,
                                    border: `1px solid ${palette.border}`,
                                    display: 'flex',
                                    flexDirection: 'column',
                                    gap: 1.25,
                                    p: 2,
                                }}
                            >
                                <Stack direction="row" spacing={1.25} sx={{ alignItems: 'flex-start' }}>
                                    <Box
                                        sx={{
                                            alignItems: 'center',
                                            backgroundColor: palette.accentSoft,
                                            border: `1px solid ${palette.border}`,
                                            color: palette.accent,
                                            display: 'flex',
                                            flexShrink: 0,
                                            height: 30,
                                            justifyContent: 'center',
                                            width: 30,
                                        }}
                                    >
                                        <Sparkles size={15} />
                                    </Box>
                                    <Box sx={{ flex: 1, minWidth: 0 }}>
                                        <Stack
                                            direction="row"
                                            spacing={1}
                                            sx={{ alignItems: 'center', flexWrap: 'wrap' }}
                                        >
                                            <Typography sx={{ color: palette.text, fontSize: 14, fontWeight: 600 }}>
                                                {text.name}
                                            </Typography>
                                            <Typography
                                                sx={{
                                                    backgroundColor: palette.panelSoft,
                                                    border: `1px solid ${palette.border}`,
                                                    color: palette.subtleText,
                                                    fontSize: 11,
                                                    lineHeight: 1.4,
                                                    px: 0.75,
                                                    py: 0.15,
                                                }}
                                            >
                                                {t('aiAssistant.pages.skills.builtin')}
                                            </Typography>
                                        </Stack>
                                        <Typography sx={{ color: palette.subtleText, fontSize: 13, lineHeight: 1.65, mt: 0.75 }}>
                                            {text.description}
                                        </Typography>
                                    </Box>
                                    <Switch
                                        checked={skill.enabled}
                                        disabled={pending}
                                        onChange={(event) =>
                                            void handleToggleSkill(skill, event.target.checked)
                                        }
                                        size="small"
                                        slotProps={{
                                            input: {
                                                'aria-label': t('aiAssistant.pages.skills.toggleSkill', {
                                                    name: text.name,
                                                }),
                                            },
                                        }}
                                        sx={{
                                            flexShrink: 0,
                                            '& .MuiSwitch-switchBase.Mui-checked': {
                                                color: palette.accent,
                                            },
                                            '& .MuiSwitch-switchBase.Mui-checked + .MuiSwitch-track': {
                                                backgroundColor: palette.accent,
                                                opacity: 1,
                                            },
                                        }}
                                    />
                                </Stack>

                                {exampleKeys.length > 0 ? (
                                    <Box sx={{ borderTop: `1px solid ${palette.border}`, pt: 1.25 }}>
                                        <Typography sx={{ color: palette.subtleText, fontSize: 11.5, fontWeight: 600 }}>
                                            {t('aiAssistant.pages.skills.examplesLabel')}
                                        </Typography>
                                        <Stack
                                            direction="row"
                                            spacing={0.75}
                                            sx={{ flexWrap: 'wrap', gap: 0.75, mt: 0.75 }}
                                        >
                                            {exampleKeys.map((key) => (
                                                <Button
                                                    key={key}
                                                    onClick={() => openChatPrompt(t(key))}
                                                    size="small"
                                                    sx={{
                                                        backgroundColor: palette.panelSoft,
                                                        borderColor: palette.border,
                                                        borderRadius: 0,
                                                        color: palette.text,
                                                        fontSize: 12,
                                                        fontWeight: 500,
                                                        minHeight: 28,
                                                        px: 1,
                                                        textTransform: 'none',
                                                        '&:hover': {
                                                            backgroundColor: palette.panelHover,
                                                            borderColor: palette.accent,
                                                        },
                                                    }}
                                                    variant="outlined"
                                                >
                                                    {t(key)}
                                                </Button>
                                            ))}
                                        </Stack>
                                    </Box>
                                ) : null}
                            </Box>
                        )
                    })}
                </Box>
            )}

            <Box
                sx={{
                    alignItems: 'center',
                    backgroundColor: palette.panelSoft,
                    border: `1px dashed ${palette.borderStrong}`,
                    display: 'flex',
                    gap: 1.25,
                    mt: 2,
                    p: 1.75,
                }}
            >
                <Box
                    sx={{
                        alignItems: 'center',
                        border: `1px solid ${palette.border}`,
                        color: palette.subtleText,
                        display: 'flex',
                        flexShrink: 0,
                        height: 30,
                        justifyContent: 'center',
                        width: 30,
                    }}
                >
                    <Plus size={15} />
                </Box>
                <Box sx={{ flex: 1, minWidth: 0 }}>
                    <Typography sx={{ color: palette.text, fontSize: 13, fontWeight: 600 }}>
                        {t('aiAssistant.pages.skills.customTitle')}
                    </Typography>
                    <Typography sx={{ color: palette.subtleText, fontSize: 12.5, lineHeight: 1.6, mt: 0.3 }}>
                        {t('aiAssistant.pages.skills.customDescription')}
                    </Typography>
                </Box>
                <Typography
                    sx={{
                        border: `1px solid ${palette.border}`,
                        color: palette.subtleText,
                        flexShrink: 0,
                        fontSize: 11,
                        px: 0.75,
                        py: 0.15,
                    }}
                >
                    {t('aiAssistant.pages.agents.comingSoon')}
                </Typography>
            </Box>
        </Box>
    )
}
