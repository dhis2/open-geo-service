import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { z } from 'zod'
import { api, ApiError, type Schemas } from '../../../api/client'
import { useInvalidatePipelines, type Destinations, type Pipeline, type SettingField, type Workflows } from '../api'
import { fromArguments, fromSettings, toArguments, toSettings, type Values } from '../formValues'
import { delivery } from '../words'

type Check = Schemas['Check']
export type Workflow = Workflows['items'][number]
export type Destination = Destinations['items'][number]

const RESERVED_IDS = ['workflows', 'destinations']

const schema = z.object({
    id: z
        .string()
        .regex(
            /^[A-Za-z0-9][A-Za-z0-9_-]*$/,
            'Start with a letter or digit, then letters, digits, underscores or hyphens',
        )
        // The server refuses these too: a pipeline there would hide GET /pipelines/workflows or /destinations.
        .refine((id) => !RESERVED_IDS.includes(id), 'Taken by a list under /pipelines; choose another id'),
    name: z.string(),
    workflow: z.string().min(1, 'Choose a workflow'),
    destination: z.string().min(1, 'Choose an output'),
    policy: z.enum(['on_update', 'manual']),
    args: z.record(z.string(), z.string().optional()),
    settings: z.record(z.string(), z.union([z.string(), z.boolean()]).optional()),
    rows: z.record(z.string(), z.array(z.record(z.string(), z.union([z.string(), z.boolean()])))),
})

/** A save the server refused; a failed validation carries the checks that did not pass. */
export class SaveError extends ApiError {
    readonly checks: Check[]

    constructor(status: number, body: unknown) {
        super(status, body)
        const detail = (body as { detail?: { checks?: { checks?: Check[] } } } | undefined)?.detail
        this.checks = (detail && typeof detail === 'object' && detail.checks?.checks) || []
    }
}

export function settingFields(destination: Destination | undefined): SettingField[] {
    return destination?.form.sections.flatMap((section) => section.fields) ?? []
}

/** The workflows and destinations by id, and the one to show for an id that names none. */
export function useChoiceLookup(offered: { workflows: Workflows; destinations: Destinations }) {
    const workflowList = offered.workflows
    const destinationList = offered.destinations
    const workflows = useMemo(() => new Map(workflowList.items.map((w) => [w.id, w])), [workflowList])
    const destinations = useMemo(() => new Map(destinationList.items.map((d) => [d.id, d])), [destinationList])
    const pickWorkflow = (id: string | null | undefined) =>
        workflows.get(id ?? '') ?? workflows.get(workflowList.default ?? '') ?? workflowList.items[0]
    const pickDestination = (id: string | null | undefined) => destinations.get(id ?? '') ?? destinationList.items[0]
    return { workflows, destinations, pickWorkflow, pickDestination }
}

/** What a page can hand the create form in the router state: a run's arguments, as its fields show them. */
export type Prefill = { args?: Values['args'] }

/**
 * The values the form opens with: the stored pipeline's, or those the query string preselects.
 * `?dataset=` binds the workflow's dataset parameters that take a dataset of its type,
 * `?features=` its feature collection parameters, and a run's arguments in the router state
 * (`Prefill`) the rest; never the interval, which each run of the pipeline gives.
 */
export function useInitialValues(
    stored: Pipeline | undefined,
    { pickWorkflow, pickDestination }: ReturnType<typeof useChoiceLookup>,
    datasets: Schemas['DatasetRecord'][],
): Values {
    const [params] = useSearchParams()
    const prefill = (useLocation().state as Prefill | null)?.args ?? {}
    return useMemo((): Values => {
        const workflow = pickWorkflow(params.get('workflow') ?? stored?.spec.workflow.id)
        const destination = pickDestination(params.get('destination') ?? stored?.spec.destination.plugin)
        const sameWorkflow = stored && workflow?.id === stored.spec.workflow.id
        const sameDestination = stored && destination?.id === stored.spec.destination.plugin
        const args = sameWorkflow ? fromArguments(stored.spec.workflow.arguments ?? {}, workflow.fields) : {}
        const dataset = datasets.find((d) => d.dataset_id === params.get('dataset'))
        const features = params.get('features')
        for (const field of stored ? [] : (workflow?.fields ?? [])) {
            if (dataset && field.kind === 'dataset' && field.item_type === dataset.itemType && !args[field.name]) {
                args[field.name] = dataset.dataset_id
            }
            if (features && field.kind === 'features' && !args[field.name]) {
                args[field.name] = features
            }
            const given = prefill[field.name]
            if (field.kind !== 'interval' && given && !args[field.name]) {
                args[field.name] = given
            }
        }
        return {
            id: stored?.spec.id ?? '',
            name: stored?.spec.name ?? '',
            workflow: workflow?.id ?? '',
            destination: destination?.id ?? '',
            policy: stored ? delivery(stored.spec).policy : 'on_update',
            args,
            ...fromSettings(
                sameDestination ? (stored.spec.destination.settings ?? {}) : {},
                settingFields(destination),
            ),
        }
        // Read once, as the form opens.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [])
}

/** The schema, with a required field of the chosen workflow or destination left empty caught before saving. */
export function useResolver({ workflows, destinations }: ReturnType<typeof useChoiceLookup>) {
    return useMemo(
        () =>
            zodResolver(
                schema.superRefine((values, context) => {
                    for (const field of workflows.get(values.workflow)?.fields ?? []) {
                        if (field.required && field.kind !== 'interval' && !values.args[field.name]?.trim()) {
                            context.addIssue({ code: 'custom', path: ['args', field.name], message: 'Required' })
                        }
                    }
                    for (const field of settingFields(destinations.get(values.destination))) {
                        const value = values.settings[field.name]
                        if (
                            field.required &&
                            field.kind !== 'rows' &&
                            field.kind !== 'boolean' &&
                            !String(value ?? '').trim()
                        ) {
                            context.addIssue({ code: 'custom', path: ['settings', field.name], message: 'Required' })
                        }
                    }
                }),
            ),
        [workflows, destinations],
    )
}

/** Creates the pipeline, or replaces the stored one, and opens its page. */
export function useSave({
    stored,
    workflow,
    fields,
}: {
    stored: Pipeline | undefined
    workflow: Workflow | undefined
    fields: SettingField[]
}) {
    const navigate = useNavigate()
    const invalidate = useInvalidatePipelines()
    const editing = stored?.spec.id
    return useMutation({
        mutationFn: async (values: Values) => {
            const definition = {
                name: values.name.trim() || null,
                workflow: { id: values.workflow, arguments: toArguments(values.args, workflow?.fields ?? []) },
                destination: {
                    plugin: values.destination,
                    settings: toSettings(values.settings, values.rows, fields),
                },
            }
            const { error, response } = stored
                ? await api.PUT('/pipelines/{pipeline_id}', {
                      params: { path: { pipeline_id: stored.spec.id } },
                      body: {
                          ...definition,
                          delivery: { mode: delivery(stored.spec).mode, policy: values.policy },
                          revision: stored.revision,
                      },
                  })
                : await api.POST('/pipelines', {
                      body: {
                          ...definition,
                          id: values.id.trim(),
                          delivery: { mode: 'dry_run', policy: values.policy },
                      },
                  })
            if (!response.ok) throw new SaveError(response.status, error)
            return values.id.trim() || editing || ''
        },
        onSuccess: async (id) => {
            await invalidate()
            navigate(`/pipelines/${encodeURIComponent(id)}`)
        },
    })
}
