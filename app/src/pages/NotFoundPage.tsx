import { Link } from 'react-router-dom'
import { PageHeader } from '../components/Page'

export function NotFoundPage() {
    return <PageHeader title="Page not found" lead={<Link to="/">Back to the overview</Link>} />
}
