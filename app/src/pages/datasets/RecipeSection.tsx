import { Button, IconWarning16, NoticeBox, Tag } from '@dhis2/ui'
import { useMutation } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type Schemas } from '../../api/client'
import { useDataSources } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Actions } from '../../components/Actions'
import { Facts } from '../../components/Page'
import { periodRange } from '../../format'
import { ingestedFrom, type DataSource, type Recipe, type RecipeParameter } from './dataSource'
import { datasetPath } from './dataset'
import { useJobControl } from './job'
import { StageTag } from './StageTag'
import styles from './AddDataset.module.css'

type Datasets = Schemas['DatasetRecord'][] | undefined

const workflowPath = (id: string) => `/workflows/${encodeURIComponent(id)}`

/**
 * A derived dataset's recipe: the workflow, the datasets it reads and the values it is run with.
 * `RunRecipe` runs it, or says why it cannot be run. With `held`, the dataset exists, and its page
 * says what updates it beside the recipe.
 */
export function RecipeSection({ recipe, datasets, held }: { recipe: Recipe; datasets: Datasets; held?: boolean }) {
    // Inputs by name, which the recipe holds by id; an id stands in until the list loads.
    const sources = useDataSources()
    const names = new Map(((sources.data ?? []) as unknown as DataSource[]).map((s) => [s.id, s.name ?? ''] as const))
    if (recipe.workflow === null) {
        return null
    }
    const workflow = <Link to={workflowPath(recipe.workflow)}>{recipe.workflow}</Link>
    if (!recipe.parameters || !recipe.missing) {
        return <p className={styles.note}>Computed by the {workflow} workflow.</p>
    }
    const { absent, drafts } = recipe.missing
    const name = (id: string) => names.get(id) || id
    const reads = recipe.reads ?? []
    const isInput = (parameter: RecipeParameter) =>
        typeof parameter.value === 'string' && reads.includes(parameter.value)
    // The datasets it reads, each under the parameter that names it; one the workflow loads by
    // itself, named by no parameter, is listed under its own id.
    const named = new Set(recipe.parameters.filter(isInput).map((p) => p.value as string))
    const inputs: [string, string][] = [
        ...recipe.parameters.filter(isInput).map((p): [string, string] => [p.name, p.value as string]),
        ...reads.filter((id) => !named.has(id)).map((id): [string, string] => [id, id]),
    ]
    const settings = recipe.parameters.filter((p) => !isInput(p))
    return (
        <>
            <p className={styles.note}>
                Computed by the {workflow} workflow.
                {!held && (recipe.input ? ` Recomputed each time ${name(recipe.input)} updates.` : ' Fixed range.')}
            </p>
            <div className={styles.recipe}>
                {inputs.length > 0 && (
                    <>
                        <h3 className={styles.subhead}>Inputs</h3>
                        <Facts
                            rows={inputs.map(([label, id]) => [
                                label,
                                <InputDataset
                                    key={label}
                                    id={id}
                                    name={name(id)}
                                    state={absent.includes(id) ? 'absent' : drafts.includes(id) ? 'draft' : 'published'}
                                />,
                            ])}
                        />
                    </>
                )}
                {settings.length > 0 && (
                    <>
                        <h3 className={styles.subhead}>Settings</h3>
                        <Facts
                            rows={settings.map((parameter) => [
                                parameter.name,
                                <ParameterValue
                                    key={parameter.name}
                                    parameter={parameter}
                                    input={recipe.input ? name(recipe.input) : ''}
                                    coverage={inputCoverage(datasets, recipe.input)}
                                />,
                            ])}
                        />
                    </>
                )}
            </div>
        </>
    )
}

/** The published range of the input whose updates rerun the recipe, if it has one. */
function inputCoverage(datasets: Datasets, input: string | null | undefined): string | null {
    const published = input ? ingestedFrom(datasets, input) : undefined
    return published?.publication.status === 'published' ? periodRange(published.extent) : null
}

/** A setting the recipe runs with: a fixed value, the workflow's default, or the input's whole range. */
function ParameterValue({
    parameter,
    input,
    coverage,
}: {
    parameter: RecipeParameter
    input: string
    coverage: string | null
}): ReactNode {
    if (parameter.source === 'input') {
        return `All of ${input}${coverage ? `, ${coverage}` : ''}`
    }
    const value = parameter.value
    const shown =
        Array.isArray(value) && value.length === 2 && value.every((end) => typeof end === 'string')
            ? `${value[0]} – ${value[1]}`
            : typeof value === 'string'
              ? value
              : JSON.stringify(value)
    return parameter.source === 'default' ? <>{shown} (default)</> : shown
}

/**
 * A dataset the recipe reads: its name, linked to its page, where it is added while it does not
 * exist, and its state, tagged as the Datasets page tags it.
 */
function InputDataset({ id, name, state }: { id: string; name: string; state: 'absent' | 'draft' | 'published' }) {
    return (
        <span className={styles.input}>
            <Link to={datasetPath(id)} title={id}>
                {name}
            </Link>
            {state === 'published' ? (
                <Tag positive>published</Tag>
            ) : state === 'draft' ? (
                <Tag neutral>unpublished</Tag>
            ) : (
                <StageTag stage="not added" />
            )}
        </span>
    )
}

/** Why the recipe cannot run now, and whether that is a fault to fix; null when it can. */
function blockedBy(recipe: Recipe): { text: string; fault: boolean } | null {
    if (recipe.problem) {
        return { text: 'Its workflow must be fixed first.', fault: true }
    }
    const waiting = [...(recipe.missing?.absent ?? []), ...(recipe.missing?.drafts ?? [])]
    return waiting.length > 0 ? { text: 'Create and publish its inputs first.', fault: false } : null
}

/**
 * Runs the recipe over its whole range with `POST /ingestions`, as an openEO job the page follows,
 * once every dataset it reads is published; or says why this instance cannot run it. With `held`,
 * the dataset exists, however it was made, and a run replaces it.
 */
export function RunRecipe({ sourceId, recipe, held }: { sourceId: string; recipe: Recipe; held?: boolean }) {
    if (recipe.workflow === null) {
        return null
    }
    const workflow = <Link to={workflowPath(recipe.workflow)}>{recipe.workflow}</Link>
    if (!recipe.registered) {
        return (
            <NoticeBox warning title="Workflow not available">
                This dataset is derived by the <strong>{recipe.workflow}</strong> workflow, which this instance does not
                have, so it cannot be {held ? 'computed again' : 'created'} here.
            </NoticeBox>
        )
    }
    if (!recipe.parameters) {
        return (
            <NoticeBox warning title="No recipe">
                Its template holds no recipe, so it cannot be {held ? 'computed again' : 'created'} here. Run the{' '}
                {workflow} workflow directly through the API or the <a href={instanceUrl('/openeo/')}>openEO editor</a>{' '}
                instead.
            </NoticeBox>
        )
    }
    return (
        <>
            {recipe.problem && (
                <NoticeBox warning title="Workflow cannot run" className={styles.notice}>
                    The {workflow} workflow cannot run this recipe as it stands: {recipe.problem}.
                </NoticeBox>
            )}
            <Actions action={held ? 'run this recipe again' : 'create this dataset'}>
                <RunForm sourceId={sourceId} held={Boolean(held)} blocked={blockedBy(recipe)} />
            </Actions>
        </>
    )
}

function RunForm({
    sourceId,
    held,
    blocked,
}: {
    sourceId: string
    held: boolean
    blocked: ReturnType<typeof blockedBy>
}) {
    const { busy, follow } = useJobControl(sourceId)
    const run = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/ingestions', {
                headers: { Prefer: 'respond-async' },
                // The whole range, replaced and published: anything else is refused for a derived data source.
                body: { dataset_id: sourceId, publish: true, overwrite: false },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: follow,
    })

    return (
        <form
            onSubmit={(event) => {
                event.preventDefault()
                run.mutate()
            }}
        >
            <div className={styles.formActions}>
                <Button primary={!held} type="submit" disabled={blocked !== null || run.isPending || busy}>
                    {held ? 'Run again' : 'Create dataset'}
                </Button>
                {blocked?.fault ? (
                    <span className={`${styles.note} ${styles.waiting}`}>
                        <IconWarning16 /> {blocked.text}
                    </span>
                ) : blocked ? (
                    <span className={styles.note}>{blocked.text}</span>
                ) : (
                    <span className={styles.note}>
                        {held
                            ? 'Replaces the dataset and publishes it. May take several minutes.'
                            : 'Computes the dataset and publishes it. May take several minutes.'}
                    </span>
                )}
            </div>
            {run.isError && (
                <NoticeBox error title="The dataset could not be computed">
                    {run.error.message}
                </NoticeBox>
            )}
        </form>
    )
}
