import { CircularProgress, IconButton, Tooltip } from '@mui/material'
import { Check, CircleAlert, Search } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { DomainCheckStatus } from './domain-check'

type IndicatorStatus = DomainCheckStatus | 'checking' | 'unchecked' | 'invalid' | 'duplicate'

export function DomainCheckIndicator({ status, messageKey = status, onCheck, inline = false }: {
    status: IndicatorStatus
    messageKey?: string
    onCheck: () => void
    inline?: boolean
}) {
    const { t } = useTranslation()
    const message = t(`appStorePage.install.domainCheck.${messageKey}`)
    const isPending = status === 'checking' || status === 'unchecked'
    const Icon = status === 'ok' ? Check : isPending ? Search : CircleAlert

    return (
        <Tooltip title={message} arrow slotProps={{ popper: { sx: { zIndex: theme => theme.zIndex.tooltip + 100 } }, tooltip: { sx: { borderRadius: 0, fontSize: 12 } } }}>
            <IconButton
                size="small"
                aria-label={message}
                onClick={event => {
                    event.stopPropagation()
                    if (status !== 'checking') onCheck()
                }}
                sx={{
                    ...(!inline && { position: 'absolute', right: 2, top: '50%', transform: 'translateY(-50%)', zIndex: 2 }),
                    p: 0.25, flexShrink: 0, bgcolor: 'background.paper',
                    color: status === 'ok' ? 'success.main' : isPending ? 'text.secondary' : 'error.main',
                }}
            >
                {status === 'checking' ? <CircularProgress size={15} /> : <Icon size={15} aria-hidden="true" />}
            </IconButton>
        </Tooltip>
    )
}