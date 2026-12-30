import { Link } from 'react-router-dom'
import { useAccount, useDatasets, useDataSources } from '../../api/queries'
import { Section } from '../../components/Page'
import { datasetPath } from './dataset'
import { progressBySource, variantGroups, type DataSource } from './dataSource'
import styles from './Derived.module.css'
import { StageTag } from './StageTag'

/**
 * The other datasets of its group: the dataset it is a variant of and that one's variants, by the
 * id of its template, each with how far it is here. No section for a dataset without variants. A
 * reader server adds nothing, so there only the ones it holds are listed.
 */
export function Variants({ sourceId }: { sourceId: string }) {
    const sources = useDataSources().data as unknown as DataSource[] | undefined
    const datasets = useDatasets({ follow: true }).data
    const reader = useAccount().data?.actions_closed === 'reader'
    if (!sources || !datasets) {
        return null
    }
    const progress = progressBySource(datasets)
    const others = (variantGroups(sources).find((group) => group.some(({ source }) => source.id === sourceId)) ?? [])
        .filter(({ source }) => source.id !== sourceId)
        .map(({ source, label }) => ({ label, id: source.id, ...progress.get(source.id) }))
        .filter(({ state }) => !reader || state === 'added')
    if (others.length === 0) {
        return null
    }
    return (
        <Section title="Variants">
            <ul className={styles.list}>
                {others.map(({ id, label, state }) => (
                    <li key={id} className={styles.name}>
                        <Link to={datasetPath(id)}>{label}</Link>
                        <StageTag stage={state ?? 'not added'} />
                    </li>
                ))}
            </ul>
        </Section>
    )
}
