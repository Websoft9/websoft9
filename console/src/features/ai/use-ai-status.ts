import { useQuery } from '@tanstack/react-query'

import { fetchAiStatus } from './ai-api'

export function useAiStatus() {
    return useQuery({
        queryKey: ['ai-status'],
        queryFn: fetchAiStatus,
        staleTime: 30_000,
        retry: false,
    })
}
