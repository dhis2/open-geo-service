import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, unwrap, type Schemas } from '../../api/client'

export type DatasetJob = Schemas['DatasetJob']

const ACTIVE: DatasetJob['status'][] = ['accepted', 'running', 'retrying']

export function isActive(job: DatasetJob | null | undefined): boolean {
    return Boolean(job && ACTIVE.includes(job.status))
}

function latestJobQuery(id: string) {
    return {
        queryKey: ['latest-job', id],
        // Null when no job has written the dataset, which `unwrap` leaves out of its type.
        queryFn: async (): Promise<DatasetJob | null> =>
            unwrap(api.GET('/datasets/{dataset_id}/latest-job', { params: { path: { dataset_id: id } } })),
    }
}

/** A dataset's latest job, whether it is still being asked for, and whether it `ended` while the page was open. */
export type FollowedJob = { job: DatasetJob | null; pending: boolean; ended: boolean }

/**
 * The latest job writing a dataset, whoever started it, asked for every second while it runs.
 * `ended` says it ended while this page was open: then what it changed is loaded again, and its
 * success is news. The page of a dataset calls this once; its forms use `useJobControl`.
 */
export function useFollowedJob(id: string): FollowedJob {
    const queryClient = useQueryClient()
    const { data, isPending } = useQuery({
        ...latestJobQuery(id),
        refetchInterval: (query) => (isActive(query.state.data) ? 1000 : false),
    })
    // The latest job when the page opened, if any.
    const [first, setFirst] = useState<DatasetJob | null>()
    if (data !== undefined && first === undefined) {
        setFirst(data)
    }
    // Once a job is cancelled, the latest can be one from before it, which is no news.
    const news =
        !first ||
        (data?.job_id === first.job_id
            ? isActive(first)
            : Date.parse(data?.created_at ?? '') >= Date.parse(first.created_at))
    const ended = Boolean(data && first !== undefined && !isActive(data) && news)
    const endedId = ended ? data?.job_id : null
    useEffect(() => {
        if (!endedId) {
            return
        }
        const changed = [
            ['dataset', id],
            ['datasets'],
            ['data-source', id],
            ['data-sources'],
            ['sync-plan', id],
            ['feature-collection', id],
            ['stac'],
        ]
        for (const queryKey of changed) {
            void queryClient.invalidateQueries({ queryKey })
        }
    }, [endedId, id, queryClient])
    return { job: data ?? null, pending: isPending, ended }
}

/** For a form that starts a job on the dataset: whether one is at work, and how to have the page follow the new one. */
export function useJobControl(id: string): { busy: boolean; follow: () => Promise<void> } {
    const queryClient = useQueryClient()
    const { data } = useQuery(latestJobQuery(id))
    return {
        busy: isActive(data),
        follow: () => queryClient.invalidateQueries({ queryKey: ['latest-job', id] }),
    }
}
