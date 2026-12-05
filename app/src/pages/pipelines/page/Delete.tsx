import { Button, Checkbox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Actions } from '../../../components/Actions'
import { Muted } from '../../../components/Page'
import { deletePipeline } from '../actions'
import { keys, type Pipeline } from '../api'
import styles from '../Pipelines.module.css'
import { Failure, Fold } from './Fold'

export function Delete({ pipeline }: { pipeline: Pipeline }) {
    const navigate = useNavigate()
    const [confirmed, setConfirmed] = useState(false)
    const client = useQueryClient()
    const id = pipeline.spec.id
    // Leaves the page before the list is reloaded, so the pipeline it shows is not asked for again.
    const action = useMutation({
        mutationFn: () => deletePipeline(id),
        onSuccess: () => {
            navigate('/pipelines')
            client.removeQueries({ queryKey: keys.one(id) })
            return client.invalidateQueries({ queryKey: keys.list })
        },
    })
    return (
        <Fold id="delete" heading="Delete" summary={<Muted>removes this pipeline from the geoservice</Muted>}>
            <p className={styles.note}>
                Removes this pipeline and its run history from the geoservice. Jobs, results and deliveries already made
                are kept.
            </p>
            <Actions action="delete this pipeline">
                <div className={styles.actions}>
                    <Checkbox
                        label="I understand"
                        checked={confirmed}
                        onChange={({ checked }) => setConfirmed(checked)}
                    />
                    <Button
                        destructive
                        disabled={!confirmed}
                        loading={action.isPending}
                        onClick={() => action.mutate()}
                    >
                        Delete pipeline
                    </Button>
                </div>
                <Failure action={action} />
            </Actions>
        </Fold>
    )
}
