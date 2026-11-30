import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  createOrganization, createWorkspace, getOrganizationMemberships, getOrganizations,
  getWorkspaces, removeOrganizationMembership, updateOrganizationMembership,
  updateWorkspace, deleteWorkspace,
  type Organization, type OrganizationMembership, type Workspace,
} from "./api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "An unexpected error occurred.";
}

function slugify(value: string) {
  return value.trim().toLowerCase().normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 80);
}

function resolveSlug(name: string, requestedSlug: string, prefix: "organization" | "workspace") {
  if (requestedSlug) {
    const normalized = requestedSlug.toLowerCase();
    return normalized.length <= 80 && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(normalized)
      ? normalized
      : "";
  }
  // Django SlugField uses ASCII by default. Keep Persian and other non-Latin
  // organization names valid by assigning a readable, collision-resistant fallback.
  return slugify(name) || `${prefix}-${crypto.randomUUID().slice(0, 8)}`;
}

export default function OrganizationWorkspace() {
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [memberships, setMemberships] = useState<OrganizationMembership[]>([]);
  const [membershipOrganizationId, setMembershipOrganizationId] = useState<number | null>(null);
  const [membershipsLoading, setMembershipsLoading] = useState(false);
  const [membershipBusyId, setMembershipBusyId] = useState<number | null>(null);
  const [workspaceBusyId, setWorkspaceBusyId] = useState<number | null>(null);
  const membershipBusyRef = useRef(false);
  const workspaceBusyRef = useRef(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selectedOrganizationIdRef = useRef<number | null>(null);
  const [workspaceOrganizationId, setWorkspaceOrganizationId] = useState<number | null>(null);
  const workspaceControllerRef = useRef<AbortController | null>(null);
  const membershipControllerRef = useRef<AbortController | null>(null);
  const [organizationsLoading, setOrganizationsLoading] = useState(true);
  const [workspacesLoading, setWorkspacesLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const selected = organizations.find((item) => item.id === selectedId) ?? null;

  const loadWorkspaces = useCallback(async (organizationId: number) => {
    workspaceControllerRef.current?.abort();
    const controller = new AbortController();
    workspaceControllerRef.current = controller;
    setWorkspacesLoading(true);
    setError(null);
    try {
      const result = await getWorkspaces(organizationId, controller.signal);
      if (!controller.signal.aborted) {
        setWorkspaces(result.results);
        setWorkspaceOrganizationId(organizationId);
      }
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorMessage(reason));
    } finally {
      if (workspaceControllerRef.current === controller) {
        workspaceControllerRef.current = null;
        setWorkspacesLoading(false);
      }
    }
  }, []);

  const refreshMemberships = useCallback(async (organizationId: number) => {
    membershipControllerRef.current?.abort();
    const controller = new AbortController();
    membershipControllerRef.current = controller;
    setMembershipsLoading(true);
    setError(null);
    try {
      const result = await getOrganizationMemberships(organizationId, controller.signal);
      if (!controller.signal.aborted && selectedOrganizationIdRef.current === organizationId) {
        setMemberships(result.results);
        setMembershipOrganizationId(organizationId);
      }
    } catch (reason) {
      if (!controller.signal.aborted && selectedOrganizationIdRef.current === organizationId) {
        setError(errorMessage(reason));
      }
    } finally {
      if (membershipControllerRef.current === controller) {
        membershipControllerRef.current = null;
        setMembershipsLoading(false);
      }
    }
  }, []);

  const loadOrganizations = useCallback(async () => {
    setOrganizationsLoading(true);
    setError(null);
    try {
      const result = await getOrganizations();
      setOrganizations(result.results);
      const activeId = selectedId !== null && result.results.some((item) => item.id === selectedId)
        ? selectedId : result.results[0]?.id ?? null;
      selectedOrganizationIdRef.current = activeId;
      setSelectedId(activeId);
      const activeOrganization = result.results.find((item) => item.id === activeId) ?? null;
      if (activeId !== null) {
        void loadWorkspaces(activeId);
        if (activeOrganization?.role === "owner") void refreshMemberships(activeId);
        else {
          membershipControllerRef.current?.abort();
          setMemberships([]);
          setMembershipOrganizationId(null);
        }
      } else {
        workspaceControllerRef.current?.abort();
        membershipControllerRef.current?.abort();
        setWorkspaces([]);
        setWorkspaceOrganizationId(null);
        setMemberships([]);
        setMembershipOrganizationId(null);
      }
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setOrganizationsLoading(false);
    }
  }, [loadWorkspaces, refreshMemberships, selectedId]);

  useEffect(() => {
    let active = true;
    getOrganizations()
      .then((result) => {
        if (!active) return;
        setOrganizations(result.results);
        const firstOrganization = result.results[0] ?? null;
        selectedOrganizationIdRef.current = firstOrganization?.id ?? null;
        setSelectedId(firstOrganization?.id ?? null);
        if (firstOrganization) {
          void loadWorkspaces(firstOrganization.id);
          if (firstOrganization.role === "owner") void refreshMemberships(firstOrganization.id);
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(errorMessage(reason));
      })
      .finally(() => {
        if (active) setOrganizationsLoading(false);
      });
    return () => {
      active = false;
      workspaceControllerRef.current?.abort();
      membershipControllerRef.current?.abort();
    };
  }, [loadWorkspaces, refreshMemberships]);



  async function changeMembershipRole(membership: OrganizationMembership, role: "admin" | "member") {
    const organizationId = selected?.id;
    if (!organizationId || selected.role !== "owner" || membershipBusyRef.current) return;
    membershipBusyRef.current = true;
    setMembershipBusyId(membership.id); setError(null); setNotice(null);
    try {
      await updateOrganizationMembership(organizationId, membership.id, role);
      await refreshMemberships(organizationId);
      setNotice("Membership role updated.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { membershipBusyRef.current = false; setMembershipBusyId(null); }
  }

  async function removeMembership(membership: OrganizationMembership) {
    const organizationId = selected?.id;
    if (!organizationId || selected.role !== "owner" || membershipBusyRef.current) return;
    if (membership.role === "owner" && visibleMemberships.filter(item => item.role === "owner").length <= 1) {
      setError("The organization must retain at least one owner."); return;
    }
    if (!window.confirm("Remove this member from the organization?")) return;
    membershipBusyRef.current = true;
    setMembershipBusyId(membership.id); setError(null); setNotice(null);
    try {
      await removeOrganizationMembership(organizationId, membership.id);
      await loadOrganizations();
      setNotice("Membership removed.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { membershipBusyRef.current = false; setMembershipBusyId(null); }
  }

  async function editWorkspace(workspace: Workspace) {
    const name = window.prompt("Workspace name", workspace.name);
    if (name === null) return;
    const trimmedName = name.trim();
    if (trimmedName.length < 2 || trimmedName.length > 120) {
      setError("Workspace name must be between 2 and 120 characters."); return;
    }
    const slugInput = window.prompt("Workspace URL slug", workspace.slug);
    if (slugInput === null) return;
    const slug = resolveSlug(trimmedName, slugInput.trim(), "workspace");
    if (!slug) { setError("Use lowercase letters, numbers, and single hyphens only."); return; }
    if (workspaceBusyRef.current) return;
    workspaceBusyRef.current = true; setWorkspaceBusyId(workspace.id); setError(null); setNotice(null);
    try {
      const updated = await updateWorkspace(workspace.id, { name: trimmedName, slug });
      setWorkspaces(current => current.map(item => item.id === updated.id ? updated : item));
      setNotice("Workspace updated.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { workspaceBusyRef.current = false; setWorkspaceBusyId(null); }
  }

  async function removeWorkspace(workspace: Workspace) {
    if (!window.confirm(`Delete workspace "${workspace.name}"? This cannot be undone.`)) return;
    if (workspaceBusyRef.current) return;
    workspaceBusyRef.current = true; setWorkspaceBusyId(workspace.id); setError(null); setNotice(null);
    try {
      await deleteWorkspace(workspace.id);
      setWorkspaces(current => current.filter(item => item.id !== workspace.id));
      setNotice("Workspace deleted.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { workspaceBusyRef.current = false; setWorkspaceBusyId(null); }
  }

  const visibleWorkspaces = workspaceOrganizationId === selectedId ? workspaces : [];
  const visibleMemberships = membershipOrganizationId === selectedId ? memberships : [];

  async function handleCreateOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    const requestedSlug = String(data.get("slug") ?? "").trim();
    const slug = resolveSlug(name, requestedSlug, "organization");
    if (savingRef.current) return;
    if (name.length < 2 || name.length > 120) {
      setError("Organization name must be between 2 and 120 characters.");
      return;
    }
    if (!slug) { setError("Use a URL slug with lowercase letters, numbers, and single hyphens only."); return; }
    savingRef.current = true;
    setSaving(true); setError(null); setNotice(null);
    try {
      const created = await createOrganization({ name, slug });
      setOrganizations((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name)));
      selectedOrganizationIdRef.current = created.id;
      setSelectedId(created.id);
      void loadWorkspaces(created.id);
      void refreshMemberships(created.id);
      form.reset();
      setNotice("Organization created. Your account is its owner.");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  async function handleCreateWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name") ?? "").trim();
    const requestedSlug = String(data.get("slug") ?? "").trim();
    const slug = resolveSlug(name, requestedSlug, "workspace");
    if (savingRef.current) return;
    if (name.length < 2 || name.length > 120) {
      setError("Workspace name must be between 2 and 120 characters.");
      return;
    }
    if (!slug) { setError("Use a URL slug with lowercase letters, numbers, and single hyphens only."); return; }
    savingRef.current = true;
    setSaving(true); setError(null); setNotice(null);
    try {
      const organizationId = selected.id;
      const created = await createWorkspace({ organization: organizationId, name, slug });
      // The organization switcher remains usable while a workspace is being
      // created. Never place a late response into another organization's list.
      if (selectedOrganizationIdRef.current === organizationId) {
        setWorkspaces((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name)));
      }
      form.reset();
      setNotice("Workspace created.");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      savingRef.current = false;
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
          <label>URL slug<input name="slug" maxLength={80} placeholder="Optional; generated when empty" /></label>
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
                <select id="organization-switcher" value={selectedId ?? ""} onChange={(event) => {
                  const organizationId = Number(event.target.value);
                  selectedOrganizationIdRef.current = organizationId;
                  setSelectedId(organizationId);
                  void loadWorkspaces(organizationId);
                  const nextOrganization = organizations.find((item) => item.id === organizationId);
                  if (nextOrganization?.role === "owner") void refreshMemberships(organizationId);
                  else {
                    membershipControllerRef.current?.abort();
                    setMemberships([]);
                    setMembershipOrganizationId(null);
                  }
                }}>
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
            <span className="muted">{visibleWorkspaces.length} loaded</span>
            <button className="secondary-button" type="button" onClick={() => void loadWorkspaces(selected.id)} disabled={workspacesLoading}>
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
          : visibleWorkspaces.length === 0 ? <div className="empty-state">No workspaces exist in this organization yet.</div>
            : <div className="order-list">{visibleWorkspaces.map((workspace) => <article className="order-card" key={workspace.id}>
              <div className="order-top"><div><h3>{workspace.name}</h3><span className="muted">{workspace.slug}</span></div><span className="status-pill">Workspace</span></div>
              <small className="muted">Created {new Date(workspace.created_at).toLocaleDateString()}</small>
              {["owner", "admin"].includes(selected.role) && <div className="form-row">
                <button className="secondary-button" type="button" disabled={workspaceBusyId === workspace.id} onClick={() => void editWorkspace(workspace)}>Edit workspace</button>
                <button className="secondary-button" type="button" disabled={workspaceBusyId === workspace.id} onClick={() => void removeWorkspace(workspace)}>{workspaceBusyId === workspace.id ? "Working…" : "Delete workspace"}</button>
              </div>}
            </article>)}</div>}
      </div>}
      {selected?.role === "owner" && <div className="seller-offers">
        <div className="section-heading">
          <div><h3>Members & access</h3><p className="muted">Owner-controlled membership and role administration</p></div>
          <button className="secondary-button" type="button" onClick={() => void refreshMemberships(selected.id)} disabled={membershipsLoading}>
            {membershipsLoading ? "Refreshing…" : "Refresh members"}
          </button>
        </div>
        {membershipsLoading ? <div className="empty-state" role="status">Loading organization members…</div>
          : visibleMemberships.length === 0 ? <div className="empty-state">No membership records returned.</div>
            : <div className="order-list">{visibleMemberships.map(member => <article className="order-card" key={member.id}>
              <div className="order-top">
                <div><strong>Account #{member.user}</strong><small className="muted">Joined {new Date(member.created_at).toLocaleDateString()}</small></div>
                <span className="status-pill">{member.role}</span>
              </div>
              <div className="form-row">
                <label>Role
                  <select value={member.role} disabled={member.role === "owner" || membershipBusyId === member.id}
                    onChange={event => void changeMembershipRole(member, event.target.value as "admin" | "member")}>
                    <option value="admin">Administrator</option>
                    <option value="member">Member</option>
                  </select>
                </label>
                <button className="secondary-button" type="button"
                  disabled={membershipBusyId === member.id || (member.role === "owner" && visibleMemberships.filter(item => item.role === "owner").length <= 1)}
                  onClick={() => void removeMembership(member)}>
                  {membershipBusyId === member.id ? "Updating…" : "Remove member"}
                </button>
              </div>
            </article>)}</div>}
        <p className="muted">The backend enforces owner-only changes and prevents removal or demotion of the final owner. Invitations are not available because no invitation API is exposed.</p>
      </div>}
      {selected && <div className="notice">
        <strong>Administration boundaries</strong>
        <span>Membership management and workspace editing/deletion use live tenant-scoped backend endpoints. Invitations, organization settings, and audit-history retrieval remain unavailable and are not simulated.</span>
      </div>}
    </section>
  );
}
