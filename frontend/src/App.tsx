import { Route, Routes } from 'react-router'
import { WorkspaceLayout } from './components/navigation/Navigation'
import { WorkspaceGate } from './components/navigation/WorkspaceGate'
import { DocumentationPage, LandingPage, MethodologyPage, NotFoundPage } from './pages/PublicPages'
import { DatasetDetailsPage, DatasetsPage, GuidelinesPage, WorkspaceOverviewPage } from './pages/WorkspacePages'
import { AnalysisPage, ExportsPage, ResultsPage, ReviewPage, RunsPage } from './pages/OperationsPages'

export default function App() {
  const workspace = import.meta.env.MODE === 'enterprise'
    ? <WorkspaceGate><WorkspaceLayout/></WorkspaceGate>
    : <WorkspaceLayout/>

  return <Routes>
    <Route path="/" element={<LandingPage/>}/><Route path="/methodology" element={<MethodologyPage/>}/><Route path="/docs" element={<DocumentationPage/>}/>
    <Route path="/workspace" element={workspace}>
      <Route index element={<WorkspaceOverviewPage/>}/><Route path="datasets" element={<DatasetsPage/>}/><Route path="datasets/:id" element={<DatasetDetailsPage/>}/>
      <Route path="guidelines" element={<GuidelinesPage/>}/>
      <Route path="analysis" element={<AnalysisPage/>}/><Route path="runs" element={<RunsPage/>}/><Route path="runs/:id" element={<ResultsPage/>}/><Route path="review" element={<ReviewPage/>}/><Route path="exports" element={<ExportsPage/>}/>
    </Route><Route path="*" element={<NotFoundPage/>}/>
  </Routes>
}
