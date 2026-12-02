import { createRoot } from 'react-dom/client'
import './styles/index.css'
import HostedNotice from './HostedNotice'
import { watchForUpdates } from './update'

if (import.meta.env.VITE_DEMO === '1') {
  const { installDemoApi } = await import('./demo-api')
  installDemoApi()
}
const { default: App } = await import('./App')

createRoot(document.getElementById('root')!).render(<>{import.meta.env.VITE_DEMO === '1' && <HostedNotice />}<App /></>)
watchForUpdates()
