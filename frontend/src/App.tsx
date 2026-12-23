import { BrowserRouter as Router, Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from '@/components/Shell/Layout';
import { ConnectionsPage } from '@/pages/ConnectionsPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { PipelinePage } from '@/pages/PipelinePage';
import { RunPage } from '@/pages/RunPage';
import { RunsPage } from '@/pages/RunsPage';

export default function App() {
  return (
    <Router>
      <Layout>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/pipelines/:pipelineId" element={<PipelinePage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:runId" element={<RunPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Layout>
    </Router>
  );
}
