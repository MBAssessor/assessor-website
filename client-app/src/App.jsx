import {useWorkWindow} from './WorkWindowContext';
import DesktopShell,{WorkspaceHelp} from './DesktopShell';
import NewRecordFormStandalone from './NewRecordForm';
import MainParameters from './MainParameters';
import DeclarationXmlPreview from './DeclarationCard';
import ReferenceData,{PartyCatalog} from './ReferenceData';
import React from "react";
import { BrowserRouter, Routes, Route, useNavigate } from "react-router-dom";
import { AuthProvider } from "./auth";
import RequireAuth from "./RequireAuth";
import Login from "./Login";
import ProjectsList from "./ProjectsList";
import ProjectDetail from "./ProjectDetail";
import OrdersList from "./OrdersList";
import OrderDetail from "./OrderDetail";
import ClientsList from "./ClientsList";
import AdminInboundMessages from "./AdminInboundMessages";
import ClientEmailsAdmin from "./ClientEmailsAdmin";
import ClientContactsAdmin from "./ClientContactsAdmin";
import AdminImapMailboxes from "./AdminImapMailboxes";
import AdminAccountingExport from "./AdminAccountingExport";
import SystemHealth from "./SystemHealth";
import RecordsArchivePage, { RecordWorkspace } from "./RecordsArchivePage";
import SubmissionsMonitor from "./SubmissionsMonitor";
import BapCertificatesPage from "./BapCertificatesPage";
import DraftsList from "./pages/Drafts/DraftsList";
import DraftDetails from "./pages/Drafts/DraftDetails";
import DraftCreate from "./pages/Drafts/DraftCreate";

function CreateRecordRoute({ xml = false }) {
  const navigate = useNavigate(), workspace=useWorkWindow();
  const move=to=>workspace.openWindow?workspace.openWindow(to,{replace:true,saved:true}):navigate(to,{replace:true});
  const Form = xml ? DeclarationXmlPreview : NewRecordFormStandalone;
  return <Form initiallyOpen onCreated={record => move(record?.id
    ? `/records/${encodeURIComponent(String(record.id))}` : '/records-archive')} />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter basename={import.meta.env.BASE_URL}>
        <DesktopShell>
              <Routes>
                <Route path="/" element={<RequireAuth><React.Fragment /></RequireAuth>} />
                <Route path="/declarations/new" element={<RequireAuth><CreateRecordRoute /></RequireAuth>} />
                <Route path="/declaration-parameters" element={<RequireAuth><MainParameters/></RequireAuth>} />
                <Route path="/declarations/xml" element={<RequireAuth><CreateRecordRoute xml /></RequireAuth>} />
                <Route path="/reference-data" element={<RequireAuth><ReferenceData/></RequireAuth>} />
                <Route path="/parties" element={<RequireAuth><PartyCatalog/></RequireAuth>} />
                <Route path="/workspace-help" element={<RequireAuth><WorkspaceHelp/></RequireAuth>} />
                <Route path="/login" element={<Login />} />

                <Route
                  path="/projects"
                  element={
                    <RequireAuth>
                      <ProjectsList />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/projects/:id"
                  element={
                    <RequireAuth>
                      <ProjectDetail />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/orders"
                  element={
                    <RequireAuth>
                      <OrdersList />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/orders/:id"
                  element={
                    <RequireAuth>
                      <OrderDetail />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/clients"
                  element={
                    <RequireAuth>
                      <ClientsList />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/admin/client-emails"
                  element={
                    <RequireAuth>
                      <ClientEmailsAdmin />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/admin/client-contacts"
                  element={
                    <RequireAuth>
                      <ClientContactsAdmin />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/admin/inbound-messages"
                  element={
                    <RequireAuth>
                      <AdminInboundMessages />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/drafts"
                  element={
                    <RequireAuth>
                      <DraftsList />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/drafts/new"
                  element={
                    <RequireAuth>
                      <DraftCreate />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/drafts/:id"
                  element={
                    <RequireAuth>
                      <DraftDetails />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/admin/imap-mailboxes"
                  element={
                    <RequireAuth>
                      <AdminImapMailboxes />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/admin/system-health"
                  element={
                    <RequireAuth>
                      <SystemHealth />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/admin/submissions-monitor"
                  element={
                    <RequireAuth>
                      <SubmissionsMonitor />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/records/:id"
                  element={<RequireAuth><RecordWorkspace /></RequireAuth>}
                />
                <Route
                  path="/records-archive"
                  element={
                    <RequireAuth>
                      <RecordsArchivePage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/admin/accounting-export"
                  element={
                    <RequireAuth>
                      <AdminAccountingExport />
                    </RequireAuth>
                  }
                />

                <Route
                  path="/admin/bap-certificates"
                  element={
                    <RequireAuth>
                      <BapCertificatesPage />
                    </RequireAuth>
                  }
                />

                <Route
                  path="*"
                  element={
                    <RequireAuth>
                      <ProjectsList />
                    </RequireAuth>
                  }
                />
              </Routes>
        </DesktopShell>
      </BrowserRouter>
    </AuthProvider>
  );
}
