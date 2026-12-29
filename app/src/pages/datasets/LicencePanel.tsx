import { Section } from '../../components/Page'
import type { Licence } from '../dataSources/dataSource'
import { linked } from './facts'
import styles from './LicencePanel.module.css'

const OBLIGATIONS: Record<string, string> = {
    attribution: 'attribution',
    'share-alike': 'share-alike',
    'non-commercial': 'non-commercial use only',
    'no-derivatives': 'no derivatives',
}

/** The licence, what it requires, and the credit to give; left out when no licence is stated. */
export function LicencePanel({
    licence,
    attribution,
    what,
}: {
    licence: Licence | null | undefined
    attribution?: string
    /** What it covers, as the sentence names it. */
    what: 'data' | 'collection'
}) {
    if (!licence?.label) {
        return null
    }
    const obligations = licence.obligations?.map((o) => OBLIGATIONS[o] ?? o)
    return (
        <Section title="Licence">
            <p className={styles.licence}>{linked(licence.label, licence.url)}</p>
            {!obligations ? (
                <p className={styles.note}>
                    What this licence requires is not recorded here: read it before serving or sharing this {what}.
                </p>
            ) : (
                obligations.length > 0 && (
                    <p className={styles.note}>
                        Serving or sharing this {what} requires {obligations.join(' and ')}.
                    </p>
                )
            )}
            {attribution && <p className={styles.note}>Credit: {attribution}</p>}
        </Section>
    )
}
