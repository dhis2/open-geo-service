import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from './client'

// One hook per resource the pages share, so each is fetched once and cached under one key.

export function useInfo() {
    return useQuery({ queryKey: ['info'], queryFn: () => unwrap(api.GET('/info')), staleTime: Infinity })
}

export function useAccount() {
    return useQuery({ queryKey: ['account'], queryFn: () => unwrap(api.GET('/account')) })
}

export function useExtent() {
    return useQuery({ queryKey: ['extent'], queryFn: () => unwrap(api.GET('/extent')), staleTime: Infinity })
}

export function useDatasets() {
    return useQuery({ queryKey: ['datasets'], queryFn: () => unwrap(api.GET('/datasets')) })
}

export function useFeatureCollections() {
    return useQuery({ queryKey: ['features'], queryFn: () => unwrap(api.GET('/features')) })
}

export function useDataSources() {
    return useQuery({ queryKey: ['data-sources'], queryFn: () => unwrap(api.GET('/data-sources')) })
}
