import { Button } from '@dhis2/ui'
import { Actions } from '../../../components/Actions'
import { Muted, Section } from '../../../components/Page'
import { setMode, usePipelineAction } from '../actions'
import { type Pipeline } from '../api'
import styles from '../Pipelines.module.css'
import { delivery } from '../words'
import { Failure } from './Fold'

const MODE_NOTES = {
    live: 'Live: runs deliver to the destination and are stored there.',
    dry_run: 'Dry run: runs deliver as dry runs; the destination validates and stores nothing.',
    paused: 'Paused: no run starts by itself and no result is sent by itself. Running jobs finish and keep their results; their deliveries are held until delivered by hand.',
}

export function Delivery({ pipeline }: { pipeline: Pipeline }) {
    const mode = delivery(pipeline.spec).mode
    const action = usePipelineAction((next: 'dry_run' | 'live' | 'paused') => setMode(pipeline.spec.id, next))
    const needsDryRun = !pipeline.approved
    const button = (next: 'dry_run' | 'live' | 'paused', label: string) => (
        <Button
            key={next}
            loading={action.isPending && action.variables === next}
            disabled={next === 'live' && needsDryRun}
            title={next === 'live' && needsDryRun ? 'Needs a passed dry run of the current bindings' : undefined}
            onClick={() => action.mutate(next)}
        >
            {label}
        </Button>
    )
    const buttons =
        mode === 'dry_run'
            ? [button('live', 'Go live'), button('paused', 'Pause')]
            : mode === 'live'
              ? [button('dry_run', 'Back to dry run'), button('paused', 'Pause')]
              : [button('dry_run', 'Resume as dry run'), button('live', 'Resume live')]
    return (
        <Section title="Delivery">
            <p className={styles.note}>{MODE_NOTES[mode]}</p>
            <Actions action="change how this pipeline delivers">
                <div className={styles.actions}>
                    {buttons}
                    <Muted>
                        Each switch re-runs every check, the destination&apos;s included. Resuming does not replay
                        updates that arrived while paused; run their interval by hand.
                    </Muted>
                </div>
                <Failure action={action} />
            </Actions>
        </Section>
    )
}
