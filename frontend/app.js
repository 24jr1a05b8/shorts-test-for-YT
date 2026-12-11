import { api } from "./api.js";
import {
  emptyState,
  errorState,
  escapeHtml,
  formatDate,
  formatDuration,
  formatFileSize,
  icon,
  statusBadge,
} from "./components.js";

const state = {
  videos: [],
  projects: [],
  detail: null,
  loading: true,
  videoError: "",
  projectError: "",
  detailError: "",
  search: "",
  busy: false,
};

const pageContent = document.querySelector("#page-content");
const toastRegion = document.querySelector("#toast-region");
const pageBreadcrumb = document.querySelector("#page-breadcrumb");
const pageSubtitle = document.querySelector("#page-subtitle");
const sidebar = document.querySelector("#sidebar");
const menuButton = document.querySelector("#mobile-menu-button");
const searchInput = document.querySelector("#workspace-search");

const pageMeta = {
  overview: ["Overview", "A little structure for your next big idea."],
  library: ["Video library", "Keep every source video in one easy-to-find place."],
  studio: ["Creation studio", "Shape a new idea into a story worth sharing."],
  projects: ["My projects", "Your ideas, scripts, and storyboards—all together."],
};

function currentRoute() {
  const segments = location.hash.slice(1).split("/").filter(Boolean);
  if (!segments.length) return { page: "overview" };
  if (segments[0] === "project" && segments[1]) {
    try {
      return { page: "project", id: decodeURIComponent(segments[1]) };
    } catch {
      return { page: "project", id: segments[1] };
    }
  }
  return { page: pageMeta[segments[0]] ? segments[0] : "overview" };
}

function filteredItems(items, getter) {
  const query = state.search.trim().toLocaleLowerCase();
  if (!query) return items;
  return items.filter((item) => getter(item).toLocaleLowerCase().includes(query));
}

function projectTitle(project) {
  return project.plan?.title || project.topic || "Untitled project";
}

function projectCard(project) {
  const progress = project.scenes?.length
    ? `${project.scenes.length} storyboard ${project.scenes.length === 1 ? "scene" : "scenes"}`
    : project.sections?.length
      ? `${project.sections.length} script ${project.sections.length === 1 ? "section" : "sections"}`
      : "Idea in progress";
  return `
    <a class="project-card" href="#project/${encodeURIComponent(project.id)}">
      <span class="project-art project-art-${escapeHtml(project.status)}">
        <span class="project-art-orbit"></span>
        <span class="project-art-mark">${icon("play", 20)}</span>
        <span class="project-art-label">${escapeHtml(project.age_target?.replaceAll("_", " ") || "Short-form")}</span>
      </span>
      <span class="project-card-body">
        <span class="project-card-topline">${statusBadge(project.status)}</span>
        <strong class="project-card-title">${escapeHtml(projectTitle(project))}</strong>
        <span class="project-card-description">${escapeHtml(project.topic || "A new creative idea")}</span>
        <span class="project-card-footer">
          <span>${icon("file", 15)} ${escapeHtml(progress)}</span>
          <span>${escapeHtml(formatDate(project.updated_at || project.created_at))}</span>
        </span>
      </span>
    </a>
  `;
}

function videoRow(video) {
  const title = video.original_filename || video.source_reference || "Untitled video";
  const source = video.source_type === "youtube" ? "YouTube" : "Upload";
  const dimensions = video.width && video.height ? `${video.width} × ${video.height}` : "—";
  return `
    <tr>
      <td>
        <span class="video-name-cell">
          <span class="video-file-icon">${icon("video", 18)}</span>
          <span class="video-name-copy">
            <strong title="${escapeHtml(title)}">${escapeHtml(title)}</strong>
            <small>${escapeHtml(source)} · ${escapeHtml(formatDate(video.created_at))}</small>
          </span>
        </span>
      </td>
      <td>${escapeHtml(formatDuration(video.duration_seconds))}</td>
      <td>${escapeHtml(dimensions)}</td>
      <td>${statusBadge(video.status)}</td>
      <td class="table-size">${escapeHtml(formatFileSize(video.file_size_bytes))}</td>
    </tr>
  `;
}

function projectGrid(projects, { compact = false } = {}) {
  if (state.projectError) return errorState(state.projectError, "refresh-projects");
  if (!projects.length) {
    return emptyState({
      iconName: "projects",
      title: state.search ? "No matching projects" : "Your next story starts here",
      description: state.search
        ? "Try another search, or clear the search field."
        : "Start with a simple idea. You can build a plan, write a script, and shape a storyboard as you go.",
      action: state.search
        ? ""
        : '<a class="button button-primary button-small" href="#studio">Create a project</a>',
    });
  }
  return `<div class="project-grid${compact ? " project-grid-compact" : ""}">${projects
    .map(projectCard)
    .join("")}</div>`;
}

function videoTable(videos, { compact = false } = {}) {
  if (state.videoError) return errorState(state.videoError, "refresh-videos");
  if (!videos.length) {
    return emptyState({
      iconName: "video",
      title: state.search ? "No matching videos" : "Your library is ready",
      description: state.search
        ? "Try a different search term."
        : "Upload a video or add a YouTube link to bring your first source into ClipMiner.",
      action: state.search
        ? ""
        : '<a class="button button-primary button-small" href="#library">Add a video</a>',
    });
  }
  return `
    <div class="table-scroll">
      <table class="video-table${compact ? " video-table-compact" : ""}">
        <thead><tr><th>Video</th><th>Duration</th><th>Resolution</th><th>Status</th><th class="table-size">Size</th></tr></thead>
        <tbody>${videos.map(videoRow).join("")}</tbody>
      </table>
    </div>
  `;
}

function sectionHeader(title, linkLabel, href, count) {
  return `
    <div class="section-heading">
      <div class="section-heading-title">
        <h2>${escapeHtml(title)}</h2>
        ${count !== "" && count != null ? `<span class="section-count">${count}</span>` : ""}
      </div>
      <a class="text-link" href="${href}">${escapeHtml(linkLabel)} ${icon("arrow", 15)}</a>
    </div>
  `;
}

function metricCard({ label, value, note, iconName, accent }) {
  return `
    <article class="metric-card">
      <div class="metric-top">
        <span class="metric-label">${escapeHtml(label)}</span>
        <span class="metric-icon metric-icon-${accent}">${icon(iconName, 18)}</span>
      </div>
      <strong class="metric-value">${escapeHtml(value)}</strong>
      <span class="metric-note">${escapeHtml(note)}</span>
    </article>
  `;
}

function renderOverview() {
  const projects = filteredItems(state.projects, (project) => `${projectTitle(project)} ${project.topic}`);
  const videos = filteredItems(state.videos, (video) => `${video.original_filename || ""} ${video.source_reference || ""}`);
  const readyVideos = state.videos.filter((video) => video.status === "ready").length;
  const storyboardCount = state.projects.filter((project) =>
    ["scenes", "assets", "narration", "composing", "ready"].includes(project.status),
  ).length;

  return `
    <div class="page-stack">
      <section class="welcome-banner">
        <div class="welcome-copy">
          <span class="banner-kicker"><span class="banner-kicker-dot"></span> YOUR CREATIVE WORKSPACE</span>
          <h1>Big ideas.<br /><span>Short stories.</span></h1>
          <p>Turn a spark of an idea into a thoughtful short-form story, one simple step at a time.</p>
          <a class="button button-light" href="#studio">Start a new project ${icon("arrow", 16)}</a>
          <span class="welcome-footnote">${icon("check", 14)} Your work stays in your workspace</span>
        </div>
        <div class="banner-art" aria-hidden="true">
          <div class="banner-sun"></div>
          <div class="banner-orbit banner-orbit-one"></div>
          <div class="banner-orbit banner-orbit-two"></div>
          <div class="banner-shape banner-shape-one"></div>
          <div class="banner-shape banner-shape-two"></div>
          <div class="banner-shape banner-shape-three"></div>
          <div class="banner-preview">
            <span class="banner-preview-stars">✳</span>
            <span class="banner-preview-play">${icon("play", 22)}</span>
            <span class="banner-preview-caption">AN IDEA, IN MOTION</span>
          </div>
          <span class="banner-float banner-float-one">${icon("sparkles", 16)} Little ideas, big impact</span>
          <span class="banner-float banner-float-two">${icon("video", 15)} Your next Short starts here</span>
        </div>
      </section>

      <section class="metric-grid" aria-label="Workspace at a glance">
        ${metricCard({ label: "Source videos", value: state.videoError ? "—" : state.videos.length, note: `${readyVideos} ready to use`, iconName: "video", accent: "lavender" })}
        ${metricCard({ label: "Creative projects", value: state.projectError ? "—" : state.projects.length, note: "Ideas in your studio", iconName: "projects", accent: "peach" })}
        ${metricCard({ label: "Storyboards", value: state.projectError ? "—" : storyboardCount, note: "Projects with scenes", iconName: "file", accent: "mint" })}
        ${metricCard({ label: "Creation stages", value: "3", note: "Plan · script · storyboard", iconName: "wand", accent: "blue" })}
      </section>

      <section class="section-panel">
        ${sectionHeader("Pick up where you left off", "All projects", "#projects", state.projects.length)}
        ${state.loading
          ? '<div class="skeleton-grid"><span class="skeleton-card"></span><span class="skeleton-card"></span><span class="skeleton-card"></span></div>'
          : projectGrid(projects.slice(0, 3), { compact: true })}
      </section>

      <section class="section-panel">
        ${sectionHeader("Your video library", "Browse library", "#library", state.videos.length)}
        ${state.loading
          ? '<div class="skeleton-table"><span></span><span></span><span></span></div>'
          : videoTable(videos.slice(0, 4), { compact: true })}
      </section>

      <section class="workflow-strip">
        <div class="workflow-strip-copy">
          <span class="workflow-kicker">A SIMPLE CREATIVE FLOW</span>
          <h2>Make something meaningful.</h2>
          <p>Keep it simple: start with an idea, give it a shape, and build a story from there.</p>
        </div>
        <div class="workflow-steps">
          <div class="workflow-step"><span class="workflow-step-icon workflow-step-idea">${icon("sparkles", 17)}</span><strong>Find your idea</strong><small>Start with a topic</small></div>
          <span class="workflow-connector"></span>
          <div class="workflow-step"><span class="workflow-step-icon workflow-step-script">${icon("file", 17)}</span><strong>Build the story</strong><small>Plan, then write</small></div>
          <span class="workflow-connector"></span>
          <div class="workflow-step"><span class="workflow-step-icon workflow-step-scenes">${icon("play", 17)}</span><strong>Shape the scenes</strong><small>Make a storyboard</small></div>
        </div>
      </section>
    </div>
  `;
}

function renderLibrary() {
  const videos = filteredItems(state.videos, (video) => `${video.original_filename || ""} ${video.source_reference || ""}`);
  return `
    <div class="page-stack">
      <section class="page-intro-row">
        <div>
          <span class="eyebrow accent-eyebrow">YOUR SOURCES</span>
          <h1 class="page-title">Video library</h1>
          <p class="page-description">A home for the videos you want to work with.</p>
        </div>
        <span class="library-total">${state.videoError ? "—" : state.videos.length} ${state.videos.length === 1 ? "video" : "videos"}</span>
      </section>
      <section class="ingest-grid">
        <form class="ingest-card upload-card" id="upload-form">
          <div class="ingest-card-heading">
            <span class="ingest-icon ingest-icon-upload">${icon("upload", 19)}</span>
            <span><strong>Upload a video</strong><small>Bring a file from your device</small></span>
          </div>
          <label class="dropzone" for="video-file">
            <input id="video-file" name="file" type="file" accept=".mp4,.mov,.mkv,.webm,video/mp4,video/quicktime,video/x-matroska,video/webm" required />
            <span class="dropzone-icon">${icon("upload", 21)}</span>
            <strong id="file-name">Choose a video to upload</strong>
            <small>MP4, MOV, MKV or WebM</small>
            <span class="browse-link">Browse files</span>
          </label>
          <button class="button button-primary ingest-submit" type="submit">
            <span data-submit-label>Add to library</span>${icon("arrow", 16)}
          </button>
        </form>

        <form class="ingest-card youtube-card" id="youtube-form">
          <div class="ingest-card-heading">
            <span class="ingest-icon ingest-icon-link">${icon("link", 19)}</span>
            <span><strong>Add from YouTube</strong><small>Use a video you have permission to process</small></span>
          </div>
          <label class="form-label" for="youtube-url">Video URL</label>
          <div class="input-with-icon">
            ${icon("link", 17)}
            <input id="youtube-url" name="url" type="url" placeholder="https://youtube.com/watch?v=…" required />
          </div>
          <label class="rights-check">
            <input type="checkbox" name="rights" required />
            <span class="custom-check">${icon("check", 12)}</span>
            <span>I own this content or have permission to process it.</span>
          </label>
          <button class="button button-secondary ingest-submit" type="submit">
            <span data-submit-label>Add video link</span>${icon("arrow", 16)}
          </button>
        </form>
      </section>

      <section class="section-panel library-table-panel">
        <div class="section-heading">
          <div class="section-heading-title"><h2>All source videos</h2>${state.videoError ? "" : `<span class="section-count">${state.videos.length}</span>`}</div>
          <button class="text-link refresh-button" data-action="refresh-videos">Refresh ${icon("clock", 14)}</button>
        </div>
        ${state.loading
          ? '<div class="skeleton-table"><span></span><span></span><span></span></div>'
          : videoTable(videos)}
      </section>
      <p class="library-note">${icon("alert", 15)} YouTube processing requires you to own the content or have permission to use it.</p>
    </div>
  `;
}

function renderStudio() {
  return `
    <div class="page-stack">
      <section class="studio-heading">
        <span class="eyebrow accent-eyebrow">CREATION STUDIO</span>
        <h1 class="page-title">What are we making?</h1>
        <p class="page-description">Every good story begins with a simple idea. Tell us yours and we'll help you shape it.</p>
      </section>
      <div class="studio-layout">
        <form class="idea-form-card" id="new-project-form">
          <div class="idea-form-top">
            <span class="idea-icon">${icon("sparkles", 20)}</span>
            <div><h2>Start with an idea</h2><p>No perfect prompt needed. A few words are plenty.</p></div>
          </div>
          <label class="form-label" for="project-topic">Your topic or idea</label>
          <textarea id="project-topic" name="topic" maxlength="500" rows="4" placeholder="e.g. Why do leaves change color in autumn?" required></textarea>
          <div class="field-footer"><span>Be curious. Be specific. Have fun.</span><span id="topic-count">0 / 500</span></div>
          <label class="form-label age-label" for="age-target">Who is this for?</label>
          <select id="age-target" name="age_target">
            <option value="preschool">Preschool · ages 3–5</option>
            <option value="early_elementary">Early elementary · ages 6–8</option>
            <option value="late_elementary">Late elementary · ages 9–11</option>
          </select>
          <button class="button button-primary create-project-button" type="submit">
            <span data-submit-label>Create my project</span>${icon("arrow", 16)}
          </button>
          <p class="form-footnote">${icon("check", 14)} This creates a draft. Nothing is generated until you choose a next step.</p>
        </form>

        <aside class="studio-guide">
          <span class="guide-kicker">A LITTLE GUIDANCE</span>
          <h2>Small steps.<br />Strong stories.</h2>
          <p>Your creation journey moves at your pace. Each stage builds on the last.</p>
          <div class="guide-stage"><span class="guide-stage-number">01</span><span><strong>Plan the story</strong><small>Set a hook and learning goal</small></span><span class="guide-stage-state">READY</span></div>
          <div class="guide-stage"><span class="guide-stage-number">02</span><span><strong>Write the script</strong><small>Turn the plan into a story</small></span><span class="guide-stage-state">NEXT</span></div>
          <div class="guide-stage"><span class="guide-stage-number">03</span><span><strong>Shape the scenes</strong><small>Build a simple storyboard</small></span><span class="guide-stage-state">AFTER</span></div>
          <span class="guide-decoration guide-decoration-one"></span><span class="guide-decoration guide-decoration-two"></span>
        </aside>
      </div>
      <section class="section-panel studio-projects">
        ${sectionHeader("Recent projects", "View all", "#projects", state.projects.length)}
        ${state.loading
          ? '<div class="skeleton-grid"><span class="skeleton-card"></span><span class="skeleton-card"></span></div>'
          : projectGrid(filteredItems(state.projects, (project) => `${projectTitle(project)} ${project.topic}`).slice(0, 2), { compact: true })}
      </section>
    </div>
  `;
}

function renderProjects() {
  const projects = filteredItems(state.projects, (project) => `${projectTitle(project)} ${project.topic}`);
  return `
    <div class="page-stack">
      <section class="page-intro-row">
        <div>
          <span class="eyebrow accent-eyebrow">YOUR WORKSPACE</span>
          <h1 class="page-title">My projects</h1>
          <p class="page-description">A collection of ideas taking shape, one stage at a time.</p>
        </div>
        <a class="button button-primary" href="#studio">${icon("plus", 17)} New project</a>
      </section>
      ${state.loading
        ? '<div class="skeleton-grid"><span class="skeleton-card"></span><span class="skeleton-card"></span><span class="skeleton-card"></span></div>'
        : projectGrid(projects)}
    </div>
  `;
}

const stageSteps = [
  { key: "plan", label: "Plan", note: "Set a title, hook, and learning goal." },
  { key: "script", label: "Script", note: "Turn the plan into a narrated story." },
  { key: "scenes", label: "Storyboard", note: "Break the script into visual scenes." },
];

function projectProgress(project) {
  return [
    Boolean(project.plan),
    Boolean(project.sections?.length),
    Boolean(project.scenes?.length),
  ];
}

function nextProjectStage(project) {
  if (!project.plan) return "plan";
  if (!project.sections?.length) return "script";
  if (!project.scenes?.length) return "scenes";
  return "";
}

function renderProjectDetail() {
  if (state.detailError) {
    return `<div class="page-stack"><a class="back-link" href="#projects">${icon("chevron", 15)} All projects</a>${errorState(state.detailError, "refresh")}</div>`;
  }
  const project = state.detail;
  if (!project) {
    return '<div class="page-loading"><span class="loading-orb"></span><span>Opening your project…</span></div>';
  }

  const progress = projectProgress(project);
  const nextStage = nextProjectStage(project);
  const stage = stageSteps.find((item) => item.key === nextStage);
  const sections = project.sections || [];
  const scenes = project.scenes || [];
  const plan = project.plan;

  return `
    <div class="page-stack project-detail-page">
      <a class="back-link" href="#projects">${icon("chevron", 15)} All projects</a>
      <section class="detail-hero">
        <div class="detail-hero-content">
          <span class="eyebrow detail-kicker">${icon("sparkles", 14)} CREATION PROJECT</span>
          <h1>${escapeHtml(projectTitle(project))}</h1>
          <p>${escapeHtml(project.topic || "A new creative idea")}</p>
          <div class="detail-meta">${statusBadge(project.status)}<span>${escapeHtml(project.age_target?.replaceAll("_", " ") || "General audience")}</span><span>Created ${escapeHtml(formatDate(project.created_at))}</span></div>
        </div>
        <div class="detail-hero-art" aria-hidden="true"><span class="detail-art-sun"></span><span class="detail-art-ring"></span><span class="detail-art-star">✳</span><span class="detail-art-play">${icon("play", 22)}</span></div>
      </section>

      ${project.error_message ? `<div class="project-error-inline" role="alert">${icon("alert", 17)}<span>${escapeHtml(project.error_message)}</span></div>` : ""}

      <section class="project-progress-panel">
        <div class="section-heading">
          <div class="section-heading-title"><h2>Your story, step by step</h2></div>
          <span class="progress-label">${progress.filter(Boolean).length} of 3 stages complete</span>
        </div>
        <div class="stage-track">
          ${stageSteps.map((item, index) => `
            <div class="stage-step${progress[index] ? " stage-complete" : item.key === nextStage ? " stage-current" : ""}">
              <span class="stage-marker">${progress[index] ? icon("check", 15) : `0${index + 1}`}</span>
              <span class="stage-step-copy"><strong>${item.label}</strong><small>${item.note}</small></span>
            </div>
            ${index < stageSteps.length - 1 ? `<span class="stage-connector${progress[index] ? " stage-connector-complete" : ""}"></span>` : ""}
          `).join("")}
        </div>
        ${stage
          ? `<button class="button button-primary stage-action" data-action="generate-stage" data-stage="${stage.key}" data-project-id="${escapeHtml(project.id)}" ${state.busy ? "disabled" : ""}>
              <span data-submit-label>${state.busy ? "Working on it…" : `${stage.key === "plan" ? "Create" : "Generate"} ${stage.label.toLowerCase()}`}</span>${icon("arrow", 16)}
            </button>`
          : `<div class="all-stages-complete">${icon("check", 16)} Your storyboard is ready. More creation stages are coming soon.</div>`}
      </section>

      ${plan
        ? `<section class="section-panel artifact-panel">
            <div class="section-heading"><div class="section-heading-title"><h2>The story plan</h2></div><span class="artifact-stage-label">STAGE 01</span></div>
            <div class="plan-content"><span class="plan-label">THE HOOK</span><p class="plan-hook">${escapeHtml(plan.hook)}</p><span class="plan-label">LEARNING OBJECTIVE</span><p class="plan-objective">${escapeHtml(plan.learning_objective)}</p></div>
          </section>`
        : ""}

      ${sections.length
        ? `<section class="section-panel artifact-panel">
            <div class="section-heading"><div class="section-heading-title"><h2>The script</h2></div><span class="artifact-stage-label">${sections.length} ${sections.length === 1 ? "SECTION" : "SECTIONS"}</span></div>
            <div class="script-list">${sections.map((section) => `
              <article class="script-section"><span class="script-sequence">${String(section.sequence).padStart(2, "0")}</span><div><h3>${escapeHtml(section.heading)}</h3><p>${escapeHtml(section.narration)}</p></div>${section.estimated_seconds == null ? "" : `<span class="script-duration">${Math.round(section.estimated_seconds)} sec</span>`}</article>
            `).join("")}</div>
          </section>`
        : ""}

      ${scenes.length
        ? `<section class="section-panel artifact-panel">
            <div class="section-heading"><div class="section-heading-title"><h2>Storyboard</h2></div><span class="artifact-stage-label">${scenes.length} SCENES</span></div>
            <div class="scene-list">${scenes.map((scene) => `
              <article class="scene-card"><span class="scene-number">SCENE ${String(scene.sequence).padStart(2, "0")}</span><h3>${escapeHtml(scene.visual_brief)}</h3><p>${escapeHtml(scene.narration_text)}</p></article>
            `).join("")}</div>
          </section>`
        : ""}
    </div>
  `;
}

function renderPage() {
  const route = currentRoute();
  const [title, subtitle] = route.page === "project"
    ? ["Project details", "A closer look at how your story is taking shape."]
    : pageMeta[route.page];
  pageBreadcrumb.textContent = title;
  pageSubtitle.textContent = subtitle;
  const activeRoute = route.page === "project" ? "projects" : route.page;
  document.querySelectorAll(".nav-link").forEach((link) => {
    link.classList.toggle("is-active", link.dataset.route === activeRoute);
    if (link.dataset.route === activeRoute) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  searchInput.placeholder = route.page === "library" ? "Search videos" : "Search projects";
  document.querySelector("#video-count").textContent = state.videoError ? "!" : state.videos.length;
  document.querySelector("#project-count").textContent = state.projectError ? "!" : state.projects.length;

  if (state.loading && route.page !== "project") {
    pageContent.innerHTML = '<div class="page-loading"><span class="loading-orb"></span><span>Preparing your workspace…</span></div>';
  } else {
    const renderers = {
      overview: renderOverview,
      library: renderLibrary,
      studio: renderStudio,
      projects: renderProjects,
      project: renderProjectDetail,
    };
    pageContent.innerHTML = renderers[route.page]();
  }
  sidebar.classList.remove("sidebar-open");
  document.querySelector("#sidebar-scrim").classList.remove("is-visible");
  menuButton.setAttribute("aria-expanded", "false");
}

let routeRequest = 0;
async function loadWorkspace() {
  const requestId = ++routeRequest;
  const route = currentRoute();
  state.loading = true;
  state.detail = null;
  state.detailError = "";
  renderPage();

  const tasks = [api.listVideos(), api.listProjects()];
  if (route.page === "project") tasks.push(api.getProject(route.id));
  const results = await Promise.allSettled(tasks);
  if (requestId !== routeRequest) return;

  state.videoError = results[0].status === "rejected" ? results[0].reason.message : "";
  state.projectError = results[1].status === "rejected" ? results[1].reason.message : "";
  if (results[0].status === "fulfilled") state.videos = results[0].value;
  if (results[1].status === "fulfilled") state.projects = results[1].value;
  if (route.page === "project") {
    const detailResult = results[2];
    if (detailResult.status === "fulfilled") state.detail = detailResult.value;
    else state.detailError = detailResult.reason.message;
  }
  state.loading = false;
  renderPage();
}

function showToast(message, type = "success") {
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `<span class="toast-icon">${icon(type === "error" ? "alert" : "check", 17)}</span><span>${escapeHtml(message)}</span>`;
  toastRegion.append(toast);
  window.setTimeout(() => {
    toast.classList.add("toast-leaving");
    window.setTimeout(() => toast.remove(), 220);
  }, 3600);
}

function setFormBusy(form, busy, label) {
  const button = form.querySelector('button[type="submit"]');
  if (!button) return;
  button.disabled = busy;
  button.classList.toggle("is-loading", busy);
  const labelNode = button.querySelector("[data-submit-label]");
  if (labelNode) {
    if (!labelNode.dataset.original) labelNode.dataset.original = labelNode.textContent;
    labelNode.textContent = busy ? label : labelNode.dataset.original;
  }
}

async function createProject(form) {
  const data = new FormData(form);
  const topic = String(data.get("topic") || "").trim();
  if (!topic) return;
  setFormBusy(form, true, "Creating your project…");
  try {
    const project = await api.createProject(topic, data.get("age_target"));
    showToast("Your project is ready for its first step.");
    location.hash = `#project/${encodeURIComponent(project.id)}`;
  } catch (error) {
    showToast(error.message, "error");
    setFormBusy(form, false);
  }
}

async function uploadVideo(form) {
  const file = form.querySelector('input[type="file"]').files[0];
  if (!file) return;
  setFormBusy(form, true, "Uploading video…");
  try {
    const video = await api.uploadVideo(file);
    state.videos = [video, ...state.videos.filter((item) => item.id !== video.id)];
    state.videoError = "";
    showToast("Video added to your library.");
    renderPage();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setFormBusy(form, false);
  }
}

async function addYouTubeVideo(form) {
  const data = new FormData(form);
  setFormBusy(form, true, "Adding video…");
  try {
    const video = await api.ingestYouTube(String(data.get("url") || "").trim());
    state.videos = [video, ...state.videos.filter((item) => item.id !== video.id)];
    state.videoError = "";
    showToast("YouTube video added to your library.");
    renderPage();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setFormBusy(form, false);
  }
}

async function generateProjectStage(button) {
  const projectId = button.dataset.projectId;
  const stage = button.dataset.stage;
  if (!projectId || !stage || state.busy) return;
  state.busy = true;
  renderPage();
  try {
    state.detail = await api.generateStage(projectId, stage);
    state.detailError = "";
    if (state.detail.status === "failed") {
      showToast(state.detail.error_message || "This stage didn’t complete. Please try again.", "error");
    } else {
      showToast(stage === "scenes" ? "Your storyboard is ready." : `${stage[0].toUpperCase()}${stage.slice(1)} complete.`);
    }
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    state.busy = false;
    if (state.detail) {
      try {
        state.projects = await api.listProjects();
        state.projectError = "";
      } catch (error) {
        state.projectError = error.message;
      }
    }
    renderPage();
  }
}

document.addEventListener("click", async (event) => {
  const routeButton = event.target.closest("[data-route-to]");
  if (routeButton) {
    location.hash = `#${routeButton.dataset.routeTo}`;
    return;
  }
  const action = event.target.closest("[data-action]");
  if (!action) return;
  if (action.dataset.action === "generate-stage") await generateProjectStage(action);
  if (action.dataset.action === "refresh" || action.dataset.action.startsWith("refresh-")) await loadWorkspace();
});

document.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (event.target.id === "new-project-form") await createProject(event.target);
  if (event.target.id === "upload-form") await uploadVideo(event.target);
  if (event.target.id === "youtube-form") await addYouTubeVideo(event.target);
});

document.addEventListener("change", (event) => {
  if (event.target.id === "video-file") {
    const fileName = document.querySelector("#file-name");
    if (fileName) fileName.textContent = event.target.files[0]?.name || "Choose a video to upload";
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id === "project-topic") {
    const counter = document.querySelector("#topic-count");
    if (counter) counter.textContent = `${event.target.value.length} / 500`;
  }
  if (event.target.id === "workspace-search") {
    const cursor = event.target.selectionStart;
    state.search = event.target.value;
    renderPage();
    searchInput.focus();
    searchInput.setSelectionRange(cursor, cursor);
  }
});

menuButton.addEventListener("click", () => {
  const isOpen = sidebar.classList.toggle("sidebar-open");
  document.querySelector("#sidebar-scrim").classList.toggle("is-visible", isOpen);
  menuButton.setAttribute("aria-expanded", String(isOpen));
});

document.querySelector("#sidebar-scrim").addEventListener("click", () => {
  sidebar.classList.remove("sidebar-open");
  document.querySelector("#sidebar-scrim").classList.remove("is-visible");
  menuButton.setAttribute("aria-expanded", "false");
});

document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) {
    event.preventDefault();
    searchInput.focus();
  }
  if (event.key === "Escape") {
    sidebar.classList.remove("sidebar-open");
    document.querySelector("#sidebar-scrim").classList.remove("is-visible");
    menuButton.setAttribute("aria-expanded", "false");
  }
});

window.addEventListener("hashchange", loadWorkspace);
if (!location.hash) location.hash = "#overview";
loadWorkspace();
