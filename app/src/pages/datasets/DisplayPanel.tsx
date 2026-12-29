import { ColourRamp, colormapLabel } from '../../components/ColourRamp'
import { ClassLegend, RangeLabel } from '../../components/Display'
import { Facts, Section } from '../../components/Page'
import type { DataSource } from '../dataSources/dataSource'

/** What the colours of a raster mean: its classes, or its display range and colour scale. */
export function DisplayPanel({ template }: { template: Pick<DataSource, 'display' | 'classes'> | null }) {
    const classes = template?.classes ?? []
    const colormap = template?.display?.colormap
    return (
        <Section title="Display">
            {classes.length > 0 ? (
                <ClassLegend classes={classes} />
            ) : (
                <>
                    <Facts
                        rows={[
                            // Above the scale it describes: the range is what makes the colours mean anything.
                            ['Display range', <RangeLabel display={template?.display} />],
                            ['Colour scale', colormapLabel(colormap)],
                        ]}
                    />
                    <ColourRamp colormap={colormap} />
                </>
            )}
        </Section>
    )
}
