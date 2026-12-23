import { BrowserRouter as Router, Navigate, Outlet, Route, Routes } from 'react-router-dom';
import { ChatPanel } from '@/components/Chat/ChatPanel';
import { Layout } from '@/components/Shell/Layout';
import { ConnectionsPage } from '@/pages/ConnectionsPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { InsidePage } from '@/pages/InsidePage';
import { PipelinePage } from '@/pages/PipelinePage';
import { RunPage } from '@/pages/RunPage';
import { RunsPage } from '@/pages/RunsPage';

export default function App() {
  return (
    <Router>
      <ChatPanel>
        <Routes>
          <Route path="/runs/:runId/inside" element={<InsidePage />} />
          <Route element={<Layout><Outlet /></Layout>}>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/pipelines/:pipelineId" element={<PipelinePage />} />
            <Route path="/runs" element={<RunsPage />} />
            <Route path="/runs/:runId" element={<RunPage />} />
            <Route path="/connections" element={<ConnectionsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </ChatPanel>
    </Router>
  );
}
