import { createContext, useContext, useEffect } from 'react'

export type AiPageContext = {
    page?: string
    app_id?: string
    endpoint_id?: number
    query?: string
    app_key?: string
}

export const AiPageContextOverrideContext = createContext<((context: AiPageContext | null) => void) | null>(null)

export function useRegisterAiPageContext(context: AiPageContext | null) {
    const setContext = useContext(AiPageContextOverrideContext)
    const signature = JSON.stringify(context)
    useEffect(() => {
        setContext?.(context)
        return () => setContext?.(null)
    }, [setContext, signature])
}

export function captureAiPageContext(pathname: string, search: string): AiPageContext {
    const params = new URLSearchParams(search)
    if (pathname === '/appstore') {
        const query = params.get('keyword')?.trim()
        const appKey = params.get('app')?.trim()
        return {
            page: 'appstore',
            ...(query ? { query } : {}),
            ...(appKey ? { app_key: appKey } : {}),
        }
    }
    if (pathname === '/myapps') {
        return { page: 'myapps' }
    }
    const detailMatch = pathname.match(/^\/myapps\/([^/]+)/)
    if (detailMatch?.[1]) {
        let appId = detailMatch[1]
        try {
            appId = decodeURIComponent(appId)
        } catch {
            // Keep the raw path segment if it is not valid percent-encoding.
        }
        return { page: 'myapp_detail', app_id: appId }
    }
    if (pathname === '/dashboard' || pathname === '/') {
        return { page: 'dashboard' }
    }
    if (pathname === '/ai') {
        return { page: 'ai' }
    }
    const segment = pathname.split('/').filter(Boolean)[0]
    return { page: segment || 'global' }
}
