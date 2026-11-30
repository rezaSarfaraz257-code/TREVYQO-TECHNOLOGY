import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  createOrganization, createWorkspace, getOrganizations, getWorkspaces,
  type Organization, type Workspace,
} from "./api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "An unexpected error occurred.";
}

function slugify(value: string) {
  return value.trim().toLowerCase().normalize("NFKD")
    .replace(/[\\u0300-\\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 80);
}

export default function OrganizationWorkspace() {
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [organizationsLoading, setOrganizationsLoading] = useState(true);
  const [workspacesLoading, setWorkspacesLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const selected = organizations.find((item) => item.id === selectedId) ?? null;

  const loadOrganizations = useCallback(async () => {
    setOrganizationsLoading(true);
    setError(null);
    try {
      const result = await getOrganizations();
      setOrganizations(result.results);
      setSelectedId((current) => current !== null && result.results.some((item) => item.id === current)
        ? current : result.results[0]?.id ?? null);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setOrganizationsLoading(false);
    }
  }, []);

  useEffect(() => { void loadOrganizations(); }, [loadOrganizations]);

  useEffect(() => {
    if (selectedId === null) {
      setWorkspaces([]);
      setWorkspacesLoading(false);
      return;
    }
    const controller = new AbortController();
    setWorkspaces([]);
    setWorkspacesLoading(true);
    setError(null);
    getWorkspaces(selectedId, controller.signal)
      .then((result) => setWorkspaces(result.results))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setWorkspacesLoading(false);
      });
    return () => controller.abort();
  }, [selectedId]);

  const refreshWorkspaces = useCallback(async () => {
    if (selectedId === null) return;
    const controller = new AbortController();
    setWorkspacesLoading(true);
    setError(null);
    try {
      const result = await getWorkspaces(selectedId, controller.signal);
      setWorkspaces(result.results);
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorMessage(reason));
    } finally {
      if (!controller.signal.aborted) setWorkspacesLoading(false);
    }
  }, [selectedId]);

  async function handleCreateOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    const slug = slugify(String(data.get("slug") || name));
    if (!slug) { setError("Enter a valid organization name or URL slug."); return; }
    setSaving(true); setError(null); setNotice(null);
    try {
      const created = await createOrganization({ name, slug });
      setOrganizations((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name)));
      setSelectedId(created.id);
      form.reset();
      setNotice("Organization created. Your account is its owner.");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    const slug = slugify(String(data.get("slug") || name));
    if (!slug) { setError("Enter a valid workspace name or URL slug."); return; }
    setSaving(true); setError(null); setNotice(null);
    try {
      const created = await createWorkspace({ organization: selected.id, name, slug });
      setWorkspaces((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name)));
      form.reset();
      setNotice("Workspace created.");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="workspace-page" aria-busy={organizationsLoading || workspacesLoading || saving}>
      <div className="section-heading">
        <div><p className="eyebrow">SAAS CONTROL PLANE</p><h2>Organizations & workspaces</h2></div>
        <button className="secondary-button" type="button" onClick={() => void loadOrganizations()} disabled={organizationsLoading}>Refresh</button>
      </div>
      <p className="panel-copy">Manage organizations linked to your account and create workspaces within organizations where your role permits it. The server remains authoritative for membership and access.</p>
      {error && <div className="notice" role="alert"><strong>Request failed</strong><span>{error}</span></div>}
      {notice && <div className="notice" role="status">{notice}</div>}
      <div className="seller-grid">
        <form className="seller-form" onSubmit={(event) => void handleCreateOrganization(event)}>
          <h3>Create organization</h3>
          <label>Organization name<input name="name" required minLength={2} maxLength={120} placeholder="Your team or company" /></label>
          <label>URL slug<input name="slug" maxLength={80} placeholder="Generated from name when empty" /></label>
          <button className="primary-button" disabled={saving}>{saving ? "Creating…" : "Create organization"}</button>
          <small>New organizations assign the creator the Owner role and record an audit event.</small>
        </form>
        <div className="seller-form">
          <h3>Your organizations</h3>
          {organizationsLoading && organizations.length === 0
            ? <div className="empty-state" role="status">Loading organizations…</div>
            : organizations.length === 0
              ? <div className="empty-state">No organizations are associated with this account yet.</div>
              : <div className="stack-form">
                <label htmlFor="organization-switcher">Active organization</label>
                <select id="organization-switcher" value={selectedId ?? ""} onChange={(event) => setSelectedId(Number(event.target.value))}>
                  {organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name} · {organization.role}</option>)}
                </select>
                {selected && <p className="muted">Role: <strong>{selected.role}</strong> · Created {new Date(selected.created_at).toLocaleDateString()}</p>}
              </div>}
        </div>
      </div>
      {selected && <div className="seller-offers">
        <div className="section-heading">
          <h3>{selected.name} workspaces</h3>
          <div className="form-row">
            <span className="muted">{workspaces.length} loaded</span>
            <button className="secondary-button" type="button" onClick={() => void refreshWorkspaces()} disabled={workspacesLoading}>
              {workspacesLoading ? "Refreshing…" : "Refresh workspaces"}
            </button>
          </div>
        </div>
        <form className="seller-form" onSubmit={(event) => void handleCreateWorkspace(event)}>
          <h3>Create workspace</h3>
          <label>Workspace name<input name="name" required minLength={2} maxLength={120} placeholder="Team, product, or project" /></label>
          <label>URL slug<input name="slug" maxLength={80} placeholder="Generated from name when empty" /></label>
          <button className="secondary-button" disabled={saving || !["owner", "admin"].includes(selected.role)}>{saving ? "Creating…" : "Create workspace"}</button>
          {!["owner", "admin"].includes(selected.role) && <small>Only organization owners and administrators can create workspaces.</small>}
        </form>
        {workspacesLoading ? <div className="empty-state" role="status">Loading workspaces…</div>
          : workspaces.length === 0 ? <div className="empty-state">No workspaces exist in this organization yet.</div>
            : <div className="order-list">{workspaces.map((workspace) => <article className="order-card" key={workspace.id}>
              <div className="order-top"><div><h3>{workspace.name}</h3><span className="muted">{workspace.slug}</span></div><span className="status-pill">Workspace</span></div>
              <small className="muted">Created {new Date(workspace.created_at).toLocaleDateString()}</small>
            </article>)}</div>}
      </div>}
      <div className="notice">
        <strong>Other administration APIs are not yet exposed.</strong>
        <span>Invitations, member and role administration, organization settings, workspace editing, and audit-history retrieval are not simulated here. They require additional backend contracts before a complete UI can be delivered.</span>
      </div>
    </section>
  );
}
