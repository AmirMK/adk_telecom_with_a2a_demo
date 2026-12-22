/**
 * Cymbal FiberNet // NaaS Customer & Admin Portal
 * Frontend Controller:
 *  - Customer Login (password: 1234567890) -> Customer Split Workspace & Graphical Flow
 *  - Admin Login (username: admin, password: admin1234567890) -> 3-Tab Admin Console:
 *      Tab 1: Dynamic Agent Model Control (passes state.model_config to async_create_session)
 *      Tab 2: System Cleaning (cleaning.py, erase_memory.py, clean_all.py with 2-step "clean all" confirmation)
 *      Tab 3: Memory Bank Viewer (populates Company & User dropdowns from Memory Bank resource & displays memories)
 */

const CUSTOMER_PASSWORD = "1234567890";
const ADMIN_USERNAME = "admin";
const ADMIN_PASSWORD = "admin1234567890";
const DEFAULT_MODEL = "gemini-helium";

// ---------------------------------------------------------------------------
// Application State
// ---------------------------------------------------------------------------
const state = {
  loginMode: "customer", // 'customer' | 'admin'
  role: null, // 'customer' | 'admin'
  resourceName: null,
  userId: null,
  sessionId: null,
  isStreaming: false,
  activeTab: "workspace", // 'workspace' | 'flow'
  activeAdminTab: "models", // 'models' | 'cleaning' | 'memory'
  viewMode: "all", // 'all' | 'response' | 'steps'
  turns: [],
  agentInfo: null,
  modelConfig: {
    telemetry_assistant_agent: DEFAULT_MODEL,
    telemetry_nl2sql_agent: DEFAULT_MODEL,
    telemetry_analysis_agent: DEFAULT_MODEL,
    jira_agent: DEFAULT_MODEL,
    bigquery_nl2sql_chase_agent: "gemini-helium",
    chase_nl2sql_model: "gemini-helium",
  },
  modelConfigVersion: 1,
  pendingCleanScript: null,
};

function getEngineIdFromResource(resourceName) {
  if (!resourceName) return "unknown";
  const parts = String(resourceName).trim().split("/");
  return parts[parts.length - 1] || "unknown";
}

function toRuntimeModelId(uiValue, agentName) {
  if (agentName === "telemetry_analysis_agent") {
    if (["gemini-helium", "gemini-3.8-flash"].includes(uiValue)) {
      return uiValue;
    }
    return DEFAULT_MODEL;
  }
  if (agentName === "bigquery_nl2sql_chase_agent" || agentName === "chase_nl2sql_model") {
    if (["gemini-helium", "gemini-3.8-flash", "gemini-4-neon"].includes(uiValue)) {
      return uiValue;
    }
    return DEFAULT_MODEL;
  }
  if (uiValue === "grok-4.7" || uiValue === "vertex_ai/xai/grok-4.7") {
    return "vertex_ai/xai/grok-4.7";
  }
  return uiValue || DEFAULT_MODEL;
}

function toUiSelectValue(runtimeModelId) {
  if (runtimeModelId === "vertex_ai/xai/grok-4.7") {
    return "grok-4.7";
  }
  return runtimeModelId || DEFAULT_MODEL;
}

// ---------------------------------------------------------------------------
// Graphical Flow Component Specifications (for Customer Tab 2 Inspector)
// ---------------------------------------------------------------------------
const FLOW_NODE_SPECS = {
  user: {
    badge: "AUTHENTICATED CLIENT",
    title: "👤 Authenticated Customer User",
    desc: "Represents the signed-in customer session. Every request sent from the Right Panel is tagged with your exact username as the ADK user_id, isolating session history and GCS chart artifacts per user.",
    meta: [
      { label: "Active Username (user_id)", value: () => state.userId || "Not signed in" },
      { label: "Active ADK Session ID", value: () => state.sessionId || "Pending" },
      { label: "Transport Protocol", value: () => "Server-Sent Events (SSE) -> Vertex AI :streamQuery" },
    ],
  },
  telemetry_assistant_agent: {
    badge: "ROOT ORCHESTRATOR AGENT",
    title: "🧠 telemetry_assistant_agent",
    desc: "Primary entry-point ADK Agent deployed on Vertex AI Reasoning Engine. Evaluates conversation context, calls request_categorizer_agent for new data inquiries, transfers execution to telemetry_nl2sql_agent, synthesizes executive findings, and invokes jira_agent when change tickets are confirmed.",
    meta: [
      { label: "Reasoning Engine Resource", value: () => state.resourceName || "Not connected" },
      { label: "Configured Model", value: () => state.modelConfig.telemetry_assistant_agent },
      { label: "Identity Mode", value: () => "AGENT_IDENTITY (mTLS Principal)" },
      { label: "Attached Tools & Sub-Agents", value: () => "TwoScopePreloadMemoryTool, AgentTool(request_categorizer_agent), AgentTool(jira_agent), sub_agents=[telemetry_nl2sql_agent]" },
    ],
  },
  request_categorizer_agent: {
    badge: "AGENT TOOL • INTENT CLASSIFIER",
    title: "🏷️ request_categorizer_agent",
    desc: "Classifies the user's request into one or more of 6 NaaS telemetry intent categories (or None if out-of-scope) before any SQL query is generated.",
    meta: [
      { label: "Invocation Type", value: () => "AgentTool (Synchronous structured tool call)" },
      { label: "Output Schema", value: () => "RequestCategorizationOutput (categories: list[CategoryType])" },
      { label: "Supported Categories", value: () => "BANDWIDTH_CHANGE_VALIDATION, USAGE_AND_FORECASTING, INCIDENT_TROUBLESHOOTING, HARDWARE_AND_INVENTORY, COST_AND_RIGHTSIZING, MULTI_SITE_COMPARISON" },
      { label: "Session State Output Key", value: () => "state['request_categories']" },
    ],
  },
  telemetry_nl2sql_agent: {
    badge: "SUB-AGENT • NL2SQL & EXECUTION",
    title: "🔄 telemetry_nl2sql_agent",
    desc: "Specialized sub-agent that receives control via transfer_to_agent. Verifies company, location, and seasonal date window, translates natural language into BigQuery SQL with +/- 15 day padding, executes the SQL via BigQuery MCP, passes results to telemetry_analysis_agent, and transfers back to root.",
    meta: [
      { label: "Invocation Type", value: () => "Sub-Agent Handoff (transfer_to_agent)" },
      { label: "Configured Model", value: () => state.modelConfig.telemetry_nl2sql_agent },
      { label: "Attached Tools", value: () => "TwoScopePreloadMemoryTool, McpToolset(BigQuery MCP: execute_sql_readonly), AgentTool(telemetry_analysis_agent)" },
    ],
  },
  bigquery_mcp: {
    badge: "EXTERNAL MCP SERVER • mTLS",
    title: "🗄️ Official Google BigQuery MCP",
    desc: "Connected via _DynamicMtlsStreamableHTTPParams using the Reasoning Engine's runtime AGENT_IDENTITY credentials. Executes read-only SQL queries against the daily circuit telemetry table.",
    meta: [
      { label: "MCP Endpoint", value: () => "https://bigquery.googleapis.com/mcp (mTLS)" },
      { label: "Allowed Tool Filter", value: () => "execute_sql_readonly" },
      { label: "Target BigQuery Table", value: () => "naas_circuit_daily_telemetry" },
    ],
  },
  telemetry_analysis_agent: {
    badge: "AGENT TOOL • TELEMETRY ANALYST",
    title: "📊 telemetry_analysis_agent",
    desc: "Analyzes the tabular SQL rows returned by BigQuery MCP with temperature=0.0 for strict numerical grounding. Produces executive summary, key findings, detailed narrative, markdown table, and structured TelemetryChartSpec.",
    meta: [
      { label: "Configured Model (Gemini Only)", value: () => state.modelConfig.telemetry_analysis_agent },
      { label: "Output Schema", value: () => "TelemetryAnalysisOutput (summary, key_findings, detailed_description, supporting_data, chart_spec)" },
      { label: "Session State Output Key", value: () => "state['analysis_result']" },
    ],
  },
  save_analysis_to_bq_callback: {
    badge: "POST-AGENT CALLBACK & STORAGE",
    title: "🖼️ save_analysis_to_bq_callback",
    desc: "Runs automatically after root_agent completes. Saves Personal & Company-scoped memories to Vertex AI Memory Bank, renders chart_spec into a high-resolution PNG via Matplotlib, saves it to Google Cloud Storage, and logs the analysis record to BigQuery.",
    meta: [
      { label: "GCS Artifact Bucket", value: () => `gs://<artifact_bucket>/${getEngineIdFromResource(state.resourceName)}/<user_id>/<session_id>/telemetry_chart.png/<version>` },
      { label: "BigQuery Audit Table", value: () => "telemetry_analysis_results" },
    ],
  },
  jira_agent: {
    badge: "AGENT TOOL + ATLASSIAN MCP",
    title: "🎫 jira_agent + Atlassian Jira MCP",
    desc: "Invoked when the user confirms filing network/bandwidth change tickets. Connects to Atlassian's MCP server to resolve the 'Cymbal Group' project and creates Upgrade and Rollback/Step-Down Jira issues with full circuit & telemetry justification.",
    meta: [
      { label: "Configured Model", value: () => state.modelConfig.jira_agent },
      { label: "Atlassian MCP Endpoint", value: () => "https://mcp.atlassian.com/v2/mcp" },
      { label: "Target Jira Project", value: () => "Cymbal Group" },
    ],
  },
};

// ---------------------------------------------------------------------------
// DOM References
// ---------------------------------------------------------------------------
const dom = {
  loginScreen: document.getElementById("login-screen"),
  loginModeCustomerBtn: document.getElementById("login-mode-customer"),
  loginModeAdminBtn: document.getElementById("login-mode-admin"),
  loginSubtitleText: document.getElementById("login-subtitle-text"),
  resourceNameFieldWrap: document.getElementById("resource-name-field-wrap"),
  loginForm: document.getElementById("login-form"),
  resourceNameInput: document.getElementById("resource-name"),
  usernameLabel: document.getElementById("username-label"),
  usernameInput: document.getElementById("username"),
  passwordInput: document.getElementById("current-password"),
  passwordHelperText: document.getElementById("password-helper-text"),
  togglePasswordBtn: document.getElementById("toggle-password-btn"),
  loginError: document.getElementById("login-error"),
  loginSubmitBtn: document.getElementById("login-submit-btn"),

  // Customer Shell
  appShell: document.getElementById("app-shell"),
  connectionDot: document.getElementById("connection-dot"),
  activeEngineDisplay: document.getElementById("active-engine-display"),
  activeUserDisplay: document.getElementById("active-user-display"),
  sessionIdDisplay: document.getElementById("session-id-display"),
  newSessionBtn: document.getElementById("new-session-btn"),
  logoutBtn: document.getElementById("logout-btn"),
  flowResourceCode: document.getElementById("flow-resource-code"),

  tabBtnWorkspace: document.getElementById("tab-btn-workspace"),
  tabBtnFlow: document.getElementById("tab-btn-flow"),
  tabPanelWorkspace: document.getElementById("tab-panel-workspace"),
  tabPanelFlow: document.getElementById("tab-panel-flow"),

  agentCanvasScroll: document.getElementById("agent-canvas-scroll"),
  agentEmptyState: document.getElementById("agent-empty-state"),
  agentTurnsContainer: document.getElementById("agent-turns-container"),

  userTurnCount: document.getElementById("user-turn-count"),
  userRequestsList: document.getElementById("user-requests-list"),
  userHistoryEmpty: document.getElementById("user-history-empty"),

  chatForm: document.getElementById("chat-form"),
  chatInput: document.getElementById("chat-input"),
  clearInputBtn: document.getElementById("clear-input-btn"),
  sendButton: document.getElementById("send-button"),
  composerStatusText: document.getElementById("composer-status-text"),

  svgUserLabel: document.getElementById("svg-user-label"),
  svgModelRoot: document.getElementById("svg-model-root"),
  svgModelNl2sql: document.getElementById("svg-model-nl2sql"),
  svgModelAnalysis: document.getElementById("svg-model-analysis"),
  svgModelJira: document.getElementById("svg-model-jira"),
  inspectorBadge: document.getElementById("inspector-badge"),
  inspectorTitle: document.getElementById("inspector-title"),
  inspectorDesc: document.getElementById("inspector-desc"),
  inspectorMetaList: document.getElementById("inspector-meta-list"),

  // Admin Shell
  adminShell: document.getElementById("admin-shell"),
  adminLogoutBtn: document.getElementById("admin-logout-btn"),
  adminPanelModels: document.getElementById("admin-panel-models"),
  adminPanelCleaning: document.getElementById("admin-panel-cleaning"),
  adminPanelMemory: document.getElementById("admin-panel-memory"),

  resetModelsBtn: document.getElementById("reset-models-btn"),
  saveModelsBtn: document.getElementById("save-models-btn"),
  modelSaveBanner: document.getElementById("model-save-banner"),
  modelConfigJsonPreview: document.getElementById("model-config-json-preview"),

  cleaningStatusLabel: document.getElementById("cleaning-status-label"),
  cleaningConsoleOutput: document.getElementById("cleaning-console-output"),

  memoryBankResourceInput: document.getElementById("memory-bank-resource-input"),
  loadMemoryFiltersBtn: document.getElementById("load-memory-filters-btn"),
  memoryCompanySelect: document.getElementById("memory-company-select"),
  memoryUserSelect: document.getElementById("memory-user-select"),
  seeMemoryBtn: document.getElementById("see-memory-btn"),
  memoryStatusBar: document.getElementById("memory-status-bar"),
  memoryResultsGrid: document.getElementById("memory-results-grid"),
  memoryCliOutput: document.getElementById("memory-cli-output"),

  // Modals
  lightboxDialog: document.getElementById("chart-lightbox-dialog"),
  lightboxTitle: document.getElementById("lightbox-title"),
  lightboxImg: document.getElementById("lightbox-img"),
  lightboxDownloadLink: document.getElementById("lightbox-download-link"),
  lightboxGcsUri: document.getElementById("lightbox-gcs-uri"),

  adminConfirmDialog: document.getElementById("admin-confirm-dialog"),
  confirmDialogKicker: document.getElementById("confirm-dialog-kicker"),
  confirmDialogTitle: document.getElementById("confirm-dialog-title"),
  confirmDialogDesc: document.getElementById("confirm-dialog-desc"),
  confirmStep1Actions: document.getElementById("confirm-step1-actions"),
  confirmCancelBtn: document.getElementById("confirm-cancel-btn"),
  confirmYesBtn: document.getElementById("confirm-yes-btn"),
  confirmStep2Box: document.getElementById("confirm-step2-box"),
  cleanAllTypeInput: document.getElementById("clean-all-type-input"),
  confirmStep2CancelBtn: document.getElementById("confirm-step2-cancel-btn"),
  confirmStep2ExecuteBtn: document.getElementById("confirm-step2-execute-btn"),
};

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", async () => {
  initDialogLightDismissFallbacks();
  initLoginScreen();
  initImeSafeEnterSubmit();
  initCustomerListeners();
  initAdminListeners();
  await loadServerDefaultsAndModelConfig();
  renderFlowInspector("telemetry_assistant_agent");

  const savedRole = sessionStorage.getItem("cymbal_role");
  const savedUser = sessionStorage.getItem("cymbal_logged_in_user");
  const savedResource = sessionStorage.getItem("cymbal_resource_name");

  if (savedResource && dom.resourceNameInput) {
    dom.resourceNameInput.value = savedResource;
  }

  if (savedRole === "admin") {
    completeAdminSignIn();
  } else if (savedRole === "customer" && savedUser && savedResource) {
    completeCustomerSignIn(savedUser, savedResource);
  }
});

function initDialogLightDismissFallbacks() {
  const dialogs = document.querySelectorAll("dialog.modal-dialog");
  dialogs.forEach((dialog) => {
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      dialog.addEventListener("click", (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        const isDialogContent =
          rect.top <= event.clientY &&
          event.clientY <= rect.top + rect.height &&
          rect.left <= event.clientX &&
          event.clientX <= rect.left + rect.width;
        if (isDialogContent) return;
        dialog.close();
      });
    }
  });
}

async function loadServerDefaultsAndModelConfig() {
  try {
    const res = await fetch("/api/admin/defaults");
    const data = await res.json();
    if (data.default_agent_resource && dom.resourceNameInput && !sessionStorage.getItem("cymbal_resource_name")) {
      dom.resourceNameInput.value = data.default_agent_resource;
    }
    if (data.default_memory_bank_resource && dom.memoryBankResourceInput) {
      dom.memoryBankResourceInput.value = data.default_memory_bank_resource;
    }
    if (data.model_config_state) {
      applyModelConfigToStateAndUI(data.model_config_state);
    }
  } catch (err) {
    console.error("Failed to load defaults:", err);
  }
}

// ---------------------------------------------------------------------------
// 1. Login Screen Logic (Customer vs Admin)
// ---------------------------------------------------------------------------
function initLoginScreen() {
  const setLoginMode = (mode) => {
    state.loginMode = mode;
    const isCustomer = mode === "customer";
    dom.loginModeCustomerBtn.classList.toggle("active", isCustomer);
    dom.loginModeCustomerBtn.setAttribute("aria-selected", String(isCustomer));
    dom.loginModeAdminBtn.classList.toggle("active", !isCustomer);
    dom.loginModeAdminBtn.setAttribute("aria-selected", String(!isCustomer));

    dom.loginError.classList.add("hidden");

    if (isCustomer) {
      dom.resourceNameFieldWrap.classList.remove("hidden");
      dom.loginSubtitleText.textContent =
        "Specify the deployed Vertex AI Reasoning Engine resource name and sign in with your customer username.";
      dom.usernameLabel.textContent = "Customer Username";
      dom.usernameInput.placeholder = "Enter your username (e.g., amir)";
      if (dom.usernameInput.value === "admin") {
        dom.usernameInput.value = "";
      }
      dom.passwordHelperText.innerHTML = "Customer password: <code>1234567890</code>";
      dom.loginSubmitBtn.textContent = "Sign In & Connect Agent";
    } else {
      dom.resourceNameFieldWrap.classList.add("hidden");
      dom.loginSubtitleText.textContent =
        "Sign in as Administrator to manage agent models, run cleanup scripts, and inspect the Memory Bank.";
      dom.usernameLabel.textContent = "Admin Username";
      dom.usernameInput.placeholder = "admin";
      dom.usernameInput.value = "admin";
      dom.passwordHelperText.innerHTML =
        "Admin username: <code>admin</code> • Password: <code>admin1234567890</code>";
      dom.loginSubmitBtn.textContent = "Sign In to Admin Console";
    }
  };

  dom.loginModeCustomerBtn.addEventListener("click", () => setLoginMode("customer"));
  dom.loginModeAdminBtn.addEventListener("click", () => setLoginMode("admin"));

  dom.togglePasswordBtn.addEventListener("click", () => {
    const isPassword = dom.passwordInput.type === "password";
    dom.passwordInput.type = isPassword ? "text" : "password";
    dom.togglePasswordBtn.textContent = isPassword ? "Hide password" : "Show password";
  });

  dom.loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const enteredUser = dom.usernameInput.value.trim();
    const enteredPass = dom.passwordInput.value;

    // Check if Admin login (either via Admin tab OR typing admin / admin1234567890)
    if (
      state.loginMode === "admin" ||
      (enteredUser.toLowerCase() === ADMIN_USERNAME && enteredPass === ADMIN_PASSWORD)
    ) {
      if (enteredUser.toLowerCase() !== ADMIN_USERNAME) {
        showLoginError("Admin username must be 'admin'.");
        dom.usernameInput.focus();
        return;
      }
      if (enteredPass !== ADMIN_PASSWORD) {
        showLoginError("Invalid Admin password. Use admin1234567890.");
        dom.passwordInput.focus();
        return;
      }
      dom.loginError.classList.add("hidden");
      completeAdminSignIn();
      return;
    }

    // Customer Login validation
    const enteredResource = dom.resourceNameInput.value.trim();
    if (!enteredResource) {
      showLoginError("Please enter the Agent Resource Name.");
      dom.resourceNameInput.focus();
      return;
    }
    if (!enteredUser) {
      showLoginError("Please enter a customer username.");
      dom.usernameInput.focus();
      return;
    }
    if (enteredPass !== CUSTOMER_PASSWORD) {
      showLoginError("Invalid customer password. The password for customers is 1234567890.");
      dom.passwordInput.focus();
      return;
    }

    dom.loginError.classList.add("hidden");
    await completeCustomerSignIn(enteredUser, enteredResource);
  });

  const handleSignOut = () => {
    if (state.isStreaming) return;
    sessionStorage.removeItem("cymbal_role");
    sessionStorage.removeItem("cymbal_logged_in_user");
    sessionStorage.removeItem("cymbal_resource_name");
    state.role = null;
    state.userId = null;
    state.resourceName = null;
    state.sessionId = null;
    state.turns = [];
    dom.agentTurnsContainer.innerHTML = "";
    dom.agentEmptyState.style.display = "block";
    dom.userRequestsList.innerHTML = "";
    dom.userRequestsList.appendChild(dom.userHistoryEmpty);
    dom.userHistoryEmpty.style.display = "block";
    dom.userTurnCount.textContent = "0 Messages";
    dom.passwordInput.value = "";
    dom.appShell.classList.add("hidden");
    dom.adminShell.classList.add("hidden");
    dom.loginScreen.classList.remove("hidden");
  };

  dom.logoutBtn.addEventListener("click", handleSignOut);
  dom.adminLogoutBtn.addEventListener("click", handleSignOut);
}

function showLoginError(msg) {
  dom.loginError.textContent = msg;
  dom.loginError.classList.remove("hidden");
}

async function completeCustomerSignIn(username, resourceName) {
  await loadServerDefaultsAndModelConfig();

  state.role = "customer";
  state.userId = username;
  state.resourceName = resourceName;
  sessionStorage.setItem("cymbal_role", "customer");
  sessionStorage.setItem("cymbal_logged_in_user", username);
  sessionStorage.setItem("cymbal_resource_name", resourceName);

  const engineId = getEngineIdFromResource(resourceName);
  if (dom.activeEngineDisplay) {
    dom.activeEngineDisplay.textContent = engineId;
    dom.activeEngineDisplay.title = resourceName;
  }
  if (dom.flowResourceCode) {
    dom.flowResourceCode.textContent = resourceName;
  }

  dom.activeUserDisplay.textContent = username;
  if (dom.svgUserLabel) {
    dom.svgUserLabel.textContent = `user_id: ${username}`;
  }

  dom.loginScreen.classList.add("hidden");
  dom.adminShell.classList.add("hidden");
  dom.appShell.classList.remove("hidden");

  fetchAgentMetadata();
  renderFlowInspector("telemetry_assistant_agent");

  await createNewSession(false);
}

async function completeAdminSignIn() {
  const enteredResource = dom.resourceNameInput ? dom.resourceNameInput.value.trim() : "";
  if (enteredResource) {
    state.resourceName = enteredResource;
    sessionStorage.setItem("cymbal_resource_name", enteredResource);
    try {
      await fetch(`/api/agent-info?resource_name=${encodeURIComponent(enteredResource)}`);
    } catch (err) {
      console.warn("Admin agent discovery warning:", err);
    }
  }
  await loadServerDefaultsAndModelConfig();

  state.role = "admin";
  state.userId = "admin";
  sessionStorage.setItem("cymbal_role", "admin");

  dom.loginScreen.classList.add("hidden");
  dom.appShell.classList.add("hidden");
  dom.adminShell.classList.remove("hidden");

  updateAdminModelPreview();
}

// ---------------------------------------------------------------------------
// 2. Admin Console Logic (Tabs 1, 2, 3)
// ---------------------------------------------------------------------------
function initAdminListeners() {
  // Admin Tab Switching
  document.querySelectorAll("[data-admin-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.adminTab;
      state.activeAdminTab = target;
      document.querySelectorAll("[data-admin-tab]").forEach((b) => {
        const isCurrent = b === btn;
        b.classList.toggle("active", isCurrent);
        b.setAttribute("aria-selected", String(isCurrent));
      });
      dom.adminPanelModels.classList.toggle("hidden", target !== "models");
      dom.adminPanelCleaning.classList.toggle("hidden", target !== "cleaning");
      dom.adminPanelMemory.classList.toggle("hidden", target !== "memory");

      if (target === "memory" && dom.memoryBankResourceInput.value.trim()) {
        fetchMemoryBankFilterOptions();
      }
    });
  });

  // Tab 1: Model Dropdown Changes
  document.querySelectorAll("[data-agent]").forEach((selectEl) => {
    selectEl.addEventListener("change", () => {
      const agentName = selectEl.dataset.agent;
      const runtimeModel = toRuntimeModelId(selectEl.value, agentName);
      state.modelConfig[agentName] = runtimeModel;
      const pill = document.getElementById(`pill-${agentName}`);
      if (pill) pill.textContent = runtimeModel;
      updateAdminModelPreview();
    });
  });

  dom.resetModelsBtn.addEventListener("click", async () => {
    state.modelConfig = {
      telemetry_assistant_agent: DEFAULT_MODEL,
      telemetry_nl2sql_agent: DEFAULT_MODEL,
      telemetry_analysis_agent: DEFAULT_MODEL,
      jira_agent: DEFAULT_MODEL,
      bigquery_nl2sql_chase_agent: "gemini-helium",
      chase_nl2sql_model: "gemini-helium",
    };
    syncModelSelectsFromState();
    await saveAdminModelConfig("Reset all agents to default models.");
  });

  dom.saveModelsBtn.addEventListener("click", async () => {
    await saveAdminModelConfig("Saved and applied new model configuration for all future customer sessions.");
  });

  // Tab 2: Cleaning Buttons & Confirmation Dialog
  document.querySelectorAll("[data-clean-script]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openCleaningConfirmDialog(btn.dataset.cleanScript);
    });
  });

  dom.confirmCancelBtn.addEventListener("click", () => dom.adminConfirmDialog.close());
  dom.confirmStep2CancelBtn.addEventListener("click", () => dom.adminConfirmDialog.close());

  dom.confirmYesBtn.addEventListener("click", async () => {
    const script = state.pendingCleanScript;
    if (!script) return;

    if (script === "clean_all.py") {
      // Reveal the 3rd box where user has to type "clean all"
      dom.confirmStep1Actions.classList.add("hidden");
      dom.confirmStep2Box.classList.remove("hidden");
      dom.cleanAllTypeInput.value = "";
      dom.confirmStep2ExecuteBtn.disabled = true;
      dom.cleanAllTypeInput.focus();
      return;
    }

    dom.adminConfirmDialog.close();
    await executeAdminCleaningScript(script);
  });

  dom.cleanAllTypeInput.addEventListener("input", () => {
    const val = dom.cleanAllTypeInput.value.trim().toLowerCase();
    dom.confirmStep2ExecuteBtn.disabled = val !== "clean all";
  });

  dom.confirmStep2ExecuteBtn.addEventListener("click", async () => {
    const val = dom.cleanAllTypeInput.value.trim().toLowerCase();
    if (val !== "clean all") return;
    dom.adminConfirmDialog.close();
    await executeAdminCleaningScript("clean_all.py", "clean all");
  });

  // Tab 3: Memory Bank Viewer
  dom.loadMemoryFiltersBtn.addEventListener("click", () => {
    fetchMemoryBankFilterOptions();
  });

  dom.memoryBankResourceInput.addEventListener("change", () => {
    if (dom.memoryBankResourceInput.value.trim()) {
      fetchMemoryBankFilterOptions();
    }
  });

  dom.seeMemoryBtn.addEventListener("click", () => {
    fetchAndDisplayMemories();
  });
}

function applyModelConfigToStateAndUI(cfgState) {
  if (!cfgState || !cfgState.model_config) return;
  const mc = cfgState.model_config;
  state.modelConfig = {
    telemetry_assistant_agent: toRuntimeModelId(mc.telemetry_assistant_agent, "telemetry_assistant_agent"),
    telemetry_nl2sql_agent: toRuntimeModelId(mc.telemetry_nl2sql_agent, "telemetry_nl2sql_agent"),
    telemetry_analysis_agent: toRuntimeModelId(mc.telemetry_analysis_agent, "telemetry_analysis_agent"),
    jira_agent: toRuntimeModelId(mc.jira_agent, "jira_agent"),
    bigquery_nl2sql_chase_agent: toRuntimeModelId(mc.bigquery_nl2sql_chase_agent || "gemini-helium", "bigquery_nl2sql_chase_agent"),
    chase_nl2sql_model: toRuntimeModelId(mc.chase_nl2sql_model || "gemini-helium", "chase_nl2sql_model"),
  };
  state.modelConfigVersion = cfgState.version || 1;
  syncModelSelectsFromState();
}

function syncModelSelectsFromState() {
  for (const [agentName, runtimeVal] of Object.entries(state.modelConfig)) {
    const selectEl = document.getElementById(`model-select-${agentName}`);
    if (selectEl) {
      selectEl.value = toUiSelectValue(runtimeVal);
    }
    const pill = document.getElementById(`pill-${agentName}`);
    if (pill) {
      pill.textContent = runtimeVal;
    }
  }
  if (dom.svgModelRoot) dom.svgModelRoot.textContent = `Model: ${state.modelConfig.telemetry_assistant_agent}`;
  if (dom.svgModelNl2sql) dom.svgModelNl2sql.textContent = `Model: ${state.modelConfig.telemetry_nl2sql_agent}`;
  if (dom.svgModelAnalysis) dom.svgModelAnalysis.textContent = `Model: ${state.modelConfig.telemetry_analysis_agent}`;
  if (dom.svgModelJira) dom.svgModelJira.textContent = `Model: ${state.modelConfig.jira_agent}`;

  updateAdminModelPreview();
}

function updateAdminModelPreview() {
  if (!dom.modelConfigJsonPreview) return;
  const samplePayload = {
    class_method: "async_create_session",
    input: {
      user_id: "<entered_username>",
      state: {
        model_config: {
          telemetry_assistant_agent: state.modelConfig.telemetry_assistant_agent,
          telemetry_nl2sql_agent: state.modelConfig.telemetry_nl2sql_agent,
          telemetry_analysis_agent: state.modelConfig.telemetry_analysis_agent,
          jira_agent: state.modelConfig.jira_agent,
          bigquery_nl2sql_chase_agent: state.modelConfig.bigquery_nl2sql_chase_agent,
          chase_nl2sql_model: state.modelConfig.chase_nl2sql_model,
        },
      },
    },
  };
  dom.modelConfigJsonPreview.textContent = JSON.stringify(samplePayload, null, 2);
}

async function saveAdminModelConfig(bannerMessage) {
  dom.saveModelsBtn.disabled = true;
  try {
    const activeResource = state.resourceName || (dom.resourceNameInput ? dom.resourceNameInput.value.trim() : "");
    const res = await fetch("/api/admin/model-config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model_config: state.modelConfig,
        resource_name: activeResource,
      }),
    });
    const saved = await res.json();
    if (!res.ok) {
      throw new Error(saved.error || "Failed to save model config");
    }
    applyModelConfigToStateAndUI(saved);
    dom.modelSaveBanner.textContent = `✓ ${bannerMessage} (Config Revision v${saved.version})`;
    dom.modelSaveBanner.classList.remove("hidden");
  } catch (err) {
    dom.modelSaveBanner.textContent = `⚠ Error saving model config: ${err.message}`;
    dom.modelSaveBanner.classList.remove("hidden");
  } finally {
    dom.saveModelsBtn.disabled = false;
  }
}

function openCleaningConfirmDialog(scriptName) {
  state.pendingCleanScript = scriptName;
  dom.confirmStep1Actions.classList.remove("hidden");
  dom.confirmStep2Box.classList.add("hidden");
  dom.cleanAllTypeInput.value = "";
  dom.confirmStep2ExecuteBtn.disabled = true;

  const descriptions = {
    "cleaning.py":
      "Are you sure you want to run cleaning.py? This will truncate the BigQuery telemetry_analysis_results table and delete all chart images in the configured GCS artifact bucket.",
    "erase_memory.py":
      "Are you sure you want to run erase_memory.py? This will permanently delete all Structured and Unstructured memory entries from the Memory Bank.",
    "clean_all.py":
      "Are you sure you want to run clean_all.py? This will truncate BigQuery, delete GCS charts, erase all memories, AND delete both deployed Reasoning Engines.",
  };

  dom.confirmDialogKicker.textContent = `CONFIRM EXECUTION • ${scriptName}`;
  dom.confirmDialogTitle.textContent = `Are you sure you want to run ${scriptName}?`;
  dom.confirmDialogDesc.textContent = descriptions[scriptName] || "Are you sure about this operation?";
  dom.adminConfirmDialog.showModal();
}

async function executeAdminCleaningScript(scriptName, confirmText = "") {
  dom.cleaningStatusLabel.textContent = `Running ${scriptName}...`;
  dom.cleaningConsoleOutput.textContent = `[Executing admin/${scriptName}...] Please wait...\n`;

  try {
    const activeResource = state.resourceName || (dom.resourceNameInput ? dom.resourceNameInput.value.trim() : "");
    const res = await fetch("/api/admin/run-script", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: scriptName,
        confirm_text: confirmText,
        resource_name: activeResource,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || `Failed to run ${scriptName}`);
    }
    dom.cleaningStatusLabel.textContent = `Completed ${scriptName} (exit code ${data.exit_code})`;
    dom.cleaningConsoleOutput.textContent = data.output || "Completed.";
  } catch (err) {
    dom.cleaningStatusLabel.textContent = `Error running ${scriptName}`;
    dom.cleaningConsoleOutput.textContent = `Error: ${err.message}`;
  }
}

async function fetchMemoryBankFilterOptions() {
  const mbResource = dom.memoryBankResourceInput.value.trim();
  if (!mbResource) {
    dom.memoryStatusBar.textContent = "Please enter a valid Memory Bank Resource Name.";
    return;
  }

  dom.loadMemoryFiltersBtn.disabled = true;
  dom.memoryStatusBar.textContent = `Connecting to Memory Bank (${mbResource}) and loading companies & users...`;

  try {
    const res = await fetch("/api/admin/memory/options", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ memory_bank_resource: mbResource }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "Failed to fetch Memory Bank options");
    }

    const prevComp = dom.memoryCompanySelect.value;
    const prevUser = dom.memoryUserSelect.value;

    dom.memoryCompanySelect.innerHTML = [
      `<option value="">-- All Companies (${data.companies.length} found) --</option>`,
      ...data.companies.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`),
    ].join("");

    dom.memoryUserSelect.innerHTML = [
      `<option value="">-- All Users (${data.users.length} found) --</option>`,
      ...data.users.map((u) => `<option value="${escapeHtml(u)}">${escapeHtml(u)}</option>`),
    ].join("");

    if (prevComp && data.companies.includes(prevComp)) {
      dom.memoryCompanySelect.value = prevComp;
    }
    if (prevUser && data.users.includes(prevUser)) {
      dom.memoryUserSelect.value = prevUser;
    }

    dom.memoryStatusBar.textContent = `✓ Connected to ${data.memory_bank_resource} • ${data.total_memories} total memory entries (${data.companies.length} companies, ${data.users.length} users). Select filters and click "See Memory".`;
  } catch (err) {
    dom.memoryStatusBar.textContent = `⚠ Error loading Memory Bank options: ${err.message}`;
  } finally {
    dom.loadMemoryFiltersBtn.disabled = false;
  }
}

async function fetchAndDisplayMemories() {
  const mbResource = dom.memoryBankResourceInput.value.trim();
  if (!mbResource) {
    dom.memoryStatusBar.textContent = "Please enter a Memory Bank Resource Name first.";
    return;
  }

  const companyVal = dom.memoryCompanySelect.value;
  const userVal = dom.memoryUserSelect.value;

  dom.seeMemoryBtn.disabled = true;
  dom.memoryStatusBar.textContent = "Fetching memories from Memory Bank...";
  dom.memoryResultsGrid.innerHTML = "";
  dom.memoryCliOutput.textContent = "Running admin/read_memory.py...";

  try {
    const res = await fetch("/api/admin/memory/read", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        memory_bank_resource: mbResource,
        company: companyVal,
        user: userVal,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "Failed to read memories");
    }

    dom.memoryCliOutput.textContent = data.script_output || "No output.";
    dom.memoryStatusBar.textContent = `Showing ${data.matched_count} matching memory entry(ies) (out of ${data.total_memories} total in Memory Bank).`;

    if (!data.items || data.items.length === 0) {
      dom.memoryResultsGrid.innerHTML = `
        <div class="admin-card">
          <p class="admin-card-desc">No memories matched the selected Company/User filters.</p>
        </div>
      `;
      return;
    }

    dom.memoryResultsGrid.innerHTML = data.items
      .map((item) => {
        const scopeBadgeClass = item.scope_kind === "COMPANY" ? "badge-mcp-bq" : "badge-agent-tool";
        const bodyHtml = item.profile && Object.keys(item.profile).length > 0
          ? `
            <div class="code-block-header">
              <span>Structured Profile (${escapeHtml(item.schema_id || "schema")})</span>
            </div>
            <pre class="json-pre">${escapeHtml(JSON.stringify(item.profile, null, 2))}</pre>
          `
          : `
            <div class="code-block-header">
              <span>Unstructured Fact</span>
            </div>
            <pre class="json-pre">${escapeHtml(item.fact || "")}</pre>
          `;

        return `
          <article class="memory-entry-card">
            <div class="memory-entry-header">
              <span class="step-badge ${scopeBadgeClass}">${escapeHtml(item.scope_kind)} • ${escapeHtml(item.scope_user_id)}</span>
              <span class="step-node-path">${escapeHtml(item.type)}</span>
            </div>
            ${bodyHtml}
            <div class="code-block-header">
              <span>ID: ${escapeHtml(item.id)}</span>
              <span>${escapeHtml(item.update_time)}</span>
            </div>
          </article>
        `;
      })
      .join("");
  } catch (err) {
    dom.memoryStatusBar.textContent = `⚠ Error reading memories: ${err.message}`;
    dom.memoryCliOutput.textContent = `Error: ${err.message}`;
  } finally {
    dom.seeMemoryBtn.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// 3. Customer Workspace Logic
// ---------------------------------------------------------------------------
function initImeSafeEnterSubmit() {
  let lastCompositionEndAt = null;

  dom.chatInput.addEventListener("compositionend", (event) => {
    lastCompositionEndAt = event.timeStamp;
  });

  dom.chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (event.isComposing || event.keyCode === 229) {
        return;
      }
      if (
        lastCompositionEndAt !== null &&
        Math.abs(event.timeStamp - lastCompositionEndAt) < 50
      ) {
        return;
      }
      dom.chatForm.requestSubmit();
    }
  });
}

function initCustomerListeners() {
  document.querySelectorAll("[data-tab-target]").forEach((tabBtn) => {
    tabBtn.addEventListener("click", () => {
      const target = tabBtn.dataset.tabTarget;
      state.activeTab = target;
      document.querySelectorAll("[data-tab-target]").forEach((b) => {
        const isCurrent = b === tabBtn;
        b.classList.toggle("active", isCurrent);
        b.setAttribute("aria-selected", String(isCurrent));
      });
      dom.tabPanelWorkspace.classList.toggle("hidden", target !== "workspace");
      dom.tabPanelFlow.classList.toggle("hidden", target !== "flow");
      if (target === "flow") {
        renderFlowInspector("telemetry_assistant_agent");
      }
    });
  });

  document.querySelectorAll(".flow-node").forEach((nodeEl) => {
    nodeEl.addEventListener("click", () => {
      document.querySelectorAll(".flow-node").forEach((n) => n.classList.remove("active-flow-node"));
      nodeEl.classList.add("active-flow-node");
      renderFlowInspector(nodeEl.dataset.nodeId);
    });
  });

  document.querySelectorAll("[data-view-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-view-mode]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.viewMode = btn.dataset.viewMode;
      applyViewModeFilter();
    });
  });

  document.getElementById("scenario-presets-grid").addEventListener("click", (e) => {
    const card = e.target.closest(".scenario-card");
    if (!card || state.isStreaming) return;
    dom.chatInput.value = card.dataset.prompt;
    dom.chatForm.requestSubmit();
  });

  dom.clearInputBtn.addEventListener("click", () => {
    dom.chatInput.value = "";
    dom.chatInput.focus();
  });

  dom.chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const message = dom.chatInput.value.trim();
    if (!message || state.isStreaming || !state.userId) return;
    sendUserRequest(message);
  });

  dom.newSessionBtn.addEventListener("click", () => createNewSession(true));
}

function renderFlowInspector(nodeId) {
  const spec = FLOW_NODE_SPECS[nodeId] || FLOW_NODE_SPECS.telemetry_assistant_agent;
  dom.inspectorBadge.textContent = spec.badge;
  dom.inspectorTitle.textContent = spec.title;
  dom.inspectorDesc.textContent = spec.desc;
  dom.inspectorMetaList.innerHTML = spec.meta
    .map(
      (item) => `
      <div class="inspector-meta-row">
        <span>${escapeHtml(item.label)}</span>
        <code>${escapeHtml(typeof item.value === "function" ? item.value() : item.value)}</code>
      </div>
    `
    )
    .join("");
}

async function fetchAgentMetadata() {
  if (!state.resourceName) return;
  try {
    const qs = new URLSearchParams({ resource_name: state.resourceName }).toString();
    const res = await fetch(`/api/agent-info?${qs}`);
    state.agentInfo = await res.json();
  } catch (err) {
    console.error("Failed to fetch agent metadata:", err);
  }
}

async function createNewSession(resetUI = false) {
  if (state.isStreaming || !state.userId || !state.resourceName) return;

  const engineId = getEngineIdFromResource(state.resourceName);
  const storageKey = `cymbal_session_${engineId}_v${state.modelConfigVersion}_${state.userId}`;
  if (!resetUI) {
    const savedSessionId = localStorage.getItem(storageKey);
    if (savedSessionId) {
      state.sessionId = savedSessionId;
      dom.sessionIdDisplay.textContent = state.sessionId;
      return;
    }
  }

  dom.sessionIdDisplay.textContent = "Creating...";
  try {
    const res = await fetch("/api/session/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: state.userId,
        resource_name: state.resourceName,
      }),
    });
    const data = await res.json();
    if (data.session && data.session.id) {
      state.sessionId = data.session.id;
      dom.sessionIdDisplay.textContent = state.sessionId;
      localStorage.setItem(storageKey, state.sessionId);
    } else {
      dom.sessionIdDisplay.textContent = "Auto-Session";
    }
    if (resetUI) {
      state.turns = [];
      dom.agentTurnsContainer.innerHTML = "";
      dom.agentEmptyState.style.display = "block";
      dom.userRequestsList.innerHTML = "";
      dom.userRequestsList.appendChild(dom.userHistoryEmpty);
      dom.userHistoryEmpty.style.display = "block";
      dom.userTurnCount.textContent = "0 Messages";
    }
  } catch (err) {
    dom.sessionIdDisplay.textContent = "Error";
    console.error("Failed to create session:", err);
  }
}

// ---------------------------------------------------------------------------
// Core Streaming Request & Turn Orchestration
// ---------------------------------------------------------------------------
async function sendUserRequest(messageText) {
  state.isStreaming = true;
  dom.chatInput.value = "";
  dom.sendButton.disabled = true;
  dom.connectionDot.className = "status-dot busy";
  dom.composerStatusText.textContent = `Running agent as user "${state.userId}"...`;
  dom.agentEmptyState.style.display = "none";

  const turnNumber = state.turns.length + 1;
  const turnId = `turn-${turnNumber}-${Date.now()}`;
  const startTime = performance.now();

  const turnObj = {
    id: turnId,
    number: turnNumber,
    query: messageText,
    steps: [],
    finalTextParts: [],
    analysisOutput: null,
    artifacts: [],
    totalTokens: 0,
    status: "streaming",
    startTime,
  };
  state.turns.push(turnObj);

  addRightPanelUserHistoryCard(turnObj);

  const turnEl = createLeftPanelTurnElement(turnObj);
  document.querySelectorAll(".turn-block").forEach((el) => el.classList.remove("active-turn"));
  dom.agentTurnsContainer.prepend(turnEl);
  dom.agentCanvasScroll.scrollTo({ top: 0, behavior: "smooth" });

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: state.userId,
        session_id: state.sessionId,
        resource_name: state.resourceName,
        message: messageText,
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${await response.text()}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let streamFinished = false;

    while (!streamFinished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        if (processSseFrame(frame, turnObj, turnEl)) {
          streamFinished = true;
          break;
        }
      }
    }

    if (buffer.trim() && !streamFinished) {
      processSseFrame(buffer, turnObj, turnEl);
    }

    try {
      await reader.cancel();
    } catch {
      // ignore cancel errors
    }

    const elapsedSec = ((performance.now() - turnObj.startTime) / 1000).toFixed(1);
    turnObj.status = "completed";
    finalizeTurnUI(turnObj, turnEl, elapsedSec);
  } catch (err) {
    turnObj.status = "error";
    renderTurnError(turnEl, err.message || String(err));
  } finally {
    state.isStreaming = false;
    dom.sendButton.disabled = false;
    dom.connectionDot.className = "status-dot online";
    dom.composerStatusText.textContent = "Ready to send";
    dom.chatInput.focus();
  }
}

function processSseFrame(frame, turnObj, turnEl) {
  const lines = frame.split("\n");
  let eventType = "message";
  let dataStr = "";

  for (const line of lines) {
    if (line.startsWith("event:")) {
      eventType = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataStr += line.slice(5).trim();
    }
  }

  if (!dataStr) return false;
  let payload;
  try {
    payload = JSON.parse(dataStr);
  } catch {
    return false;
  }

  if (eventType === "session" && payload.session_id) {
    state.sessionId = payload.session_id;
    dom.sessionIdDisplay.textContent = state.sessionId;
    if (state.userId && state.resourceName) {
      const engineId = getEngineIdFromResource(state.resourceName);
      localStorage.setItem(
        `cymbal_session_${engineId}_v${state.modelConfigVersion}_${state.userId}`,
        state.sessionId
      );
    }
    return false;
  }

  if (eventType === "stream_end") {
    return true;
  }

  if (eventType === "stream_error") {
    renderTurnError(turnEl, payload.error || "Unknown stream error");
    return true;
  }

  if (eventType === "agent_event") {
    handleAgentEvent(payload, turnObj, turnEl);
  }

  return false;
}

function handleAgentEvent(event, turnObj, turnEl) {
  const author = event.author || "telemetry_assistant_agent";
  const nodePath = (event.node_info && event.node_info.path) || author;
  const usage = event.usage_metadata || {};
  const actions = event.actions || {};
  const parts = (event.content && event.content.parts) || [];

  if (usage.total_token_count) {
    turnObj.totalTokens += usage.total_token_count;
  }

  for (const part of parts) {
    if (part.function_call) {
      const fc = part.function_call;
      const stepInfo = classifyFunctionCall(fc, author, nodePath, usage);
      turnObj.steps.push(stepInfo);
      appendStepCardToDOM(turnEl, stepInfo, turnObj.steps.length);
    }

    if (part.function_response) {
      const fr = part.function_response;
      const stepInfo = classifyFunctionResponse(fr, author, nodePath, actions);
      turnObj.steps.push(stepInfo);
      appendStepCardToDOM(turnEl, stepInfo, turnObj.steps.length);

      if (fr.name === "telemetry_analysis_agent" && fr.response) {
        turnObj.analysisOutput = fr.response;
        renderStructuredAnalystDeepDive(turnEl, fr.response);
      }
    }

    if (part.text && part.text.trim()) {
      turnObj.finalTextParts.push({
        author,
        nodePath,
        text: part.text.trim(),
        usage,
      });

      const stepInfo = {
        kind: "synthesis",
        badgeClass: "badge-synthesis",
        badgeText: "AGENT RESPONSE",
        headline: `${author} generated response`,
        author,
        nodePath,
        tokens: usage.total_token_count || null,
        detailsHtml: `
          <div class="code-block-header">
            <span>Response Text (${escapeHtml(author)})</span>
            <span>Model: ${escapeHtml(event.model_version || state.modelConfig[author] || DEFAULT_MODEL)}</span>
          </div>
          <pre class="json-pre">${escapeHtml(part.text.trim())}</pre>
        `,
      };
      turnObj.steps.push(stepInfo);
      appendStepCardToDOM(turnEl, stepInfo, turnObj.steps.length);
      renderFinalResponseText(turnEl, turnObj);
    }
  }

  if (event.resolved_artifacts) {
    for (const [filename, artMeta] of Object.entries(event.resolved_artifacts)) {
      turnObj.artifacts.push({ filename, ...artMeta });
      const stepInfo = {
        kind: "artifact",
        badgeClass: "badge-artifact",
        badgeText: "ARTIFACT • GCS",
        headline: `Saved chart artifact ${filename} (v${artMeta.version}) to GCS & logged to BigQuery`,
        author,
        nodePath,
        tokens: null,
        detailsHtml: `
          <div class="code-block-header">
            <span>ADK after_agent_callback (save_analysis_to_bq_callback)</span>
            <span>User: ${escapeHtml(state.userId)}</span>
          </div>
          <pre class="json-pre">${escapeHtml(
            JSON.stringify(
              {
                artifact_filename: filename,
                gcs_uri: artMeta.gcs_uri,
                bigquery_audit_table: "telemetry_analysis_results",
              },
              null,
              2
            )
          )}</pre>
        `,
      };
      turnObj.steps.push(stepInfo);
      appendStepCardToDOM(turnEl, stepInfo, turnObj.steps.length);
      renderChartArtifactInTurn(turnEl, filename, artMeta, turnObj.analysisOutput);
    }
  }

  updateTurnMetricsBanner(turnObj, turnEl);
}

function classifyFunctionCall(fc, author, nodePath, usage) {
  const name = fc.name || "tool";
  const args = fc.args || {};
  const tokens = usage.total_token_count || null;

  if (name === "request_categorizer_agent") {
    return {
      badgeClass: "badge-agent-tool",
      badgeText: "AGENT TOOL CALL",
      headline: `Calling request_categorizer_agent`,
      author,
      nodePath,
      tokens,
      detailsHtml: `
        <div class="code-block-header">
          <span>Input to request_categorizer_agent</span>
        </div>
        <pre class="json-pre">${escapeHtml(JSON.stringify(args, null, 2))}</pre>
      `,
    };
  }

  if (name === "transfer_to_agent") {
    const target = args.agent_name || "sub_agent";
    return {
      badgeClass: "badge-handoff",
      badgeText: "AGENT HANDOFF",
      headline: `Transferring from ${author} to ${target}`,
      author,
      nodePath,
      tokens,
      detailsHtml: `
        <div class="code-block-header">
          <span>ADK Sub-Agent Transfer</span>
        </div>
        <pre class="json-pre">${escapeHtml(JSON.stringify(args, null, 2))}</pre>
      `,
    };
  }

  if (name === "execute_sql_readonly") {
    const sqlQuery = args.query || "";
    return {
      badgeClass: "badge-mcp-bq",
      badgeText: "MCP • BIGQUERY SQL",
      headline: `Running BigQuery MCP tool: execute_sql_readonly`,
      author,
      nodePath,
      tokens,
      autoExpand: true,
      detailsHtml: `
        <div class="code-block-header">
          <span>Generated BigQuery SQL Query</span>
          <span>Table: naas_circuit_daily_telemetry</span>
        </div>
        <pre class="sql-pre">${escapeHtml(sqlQuery)}</pre>
      `,
    };
  }

  if (name === "telemetry_analysis_agent") {
    return {
      badgeClass: "badge-agent-tool",
      badgeText: "AGENT TOOL CALL",
      headline: `Calling telemetry_analysis_agent with SQL results`,
      author,
      nodePath,
      tokens,
      detailsHtml: `
        <div class="code-block-header">
          <span>Input Payload to telemetry_analysis_agent</span>
        </div>
        <pre class="json-pre">${escapeHtml(JSON.stringify(args, null, 2))}</pre>
      `,
    };
  }

  if (name === "jira_agent" || name.toLowerCase().includes("jira") || name.toLowerCase().includes("atlassian")) {
    return {
      badgeClass: "badge-mcp-jira",
      badgeText: name === "jira_agent" ? "AGENT TOOL • JIRA" : "MCP • JIRA",
      headline: `Calling ${name} for Cymbal Group Jira ticket`,
      author,
      nodePath,
      tokens,
      autoExpand: true,
      detailsHtml: `<pre class="json-pre">${escapeHtml(JSON.stringify(args, null, 2))}</pre>`,
    };
  }

  return {
    badgeClass: "badge-agent-tool",
    badgeText: "TOOL CALL",
    headline: `${author} called ${name}`,
    author,
    nodePath,
    tokens,
    detailsHtml: `<pre class="json-pre">${escapeHtml(JSON.stringify(args, null, 2))}</pre>`,
  };
}

function classifyFunctionResponse(fr, author, nodePath, actions) {
  const name = fr.name || "tool";
  const resp = fr.response || {};

  if (name === "request_categorizer_agent") {
    const cats = resp.categories || [];
    const pills =
      cats.length > 0
        ? cats.map((c) => `<span class="category-tag-pill">${escapeHtml(c)}</span>`).join("")
        : `<span class="category-tag-pill">NONE</span>`;

    return {
      badgeClass: "badge-agent-tool",
      badgeText: "INTENT CLASSIFIED",
      headline: `Classified intent: ${cats.join(", ") || "None"}`,
      author,
      nodePath,
      autoExpand: true,
      detailsHtml: `
        <div class="code-block-header">
          <span>RequestCategorizationOutput</span>
        </div>
        <div class="category-pills-row">${pills}</div>
      `,
    };
  }

  if (name === "transfer_to_agent") {
    const target = actions.transfer_to_agent || "agent";
    return {
      badgeClass: "badge-handoff",
      badgeText: "HANDOFF COMPLETE",
      headline: `Now running in ${target}`,
      author,
      nodePath,
      detailsHtml: `<pre class="json-pre">${escapeHtml(JSON.stringify({ active_agent: target }, null, 2))}</pre>`,
    };
  }

  if (name === "execute_sql_readonly") {
    let previewText = JSON.stringify(resp, null, 2);
    let rowSummary = "BigQuery MCP returned telemetry rows";
    try {
      if (resp.content && Array.isArray(resp.content) && resp.content[0] && resp.content[0].text) {
        const parsedInner = JSON.parse(resp.content[0].text);
        if (parsedInner.rows && Array.isArray(parsedInner.rows)) {
          rowSummary = `BigQuery MCP returned ${parsedInner.rows.length} daily telemetry rows`;
        }
        previewText = JSON.stringify(parsedInner, null, 2);
      }
    } catch {
      // keep default
    }
    return {
      badgeClass: "badge-mcp-bq",
      badgeText: "MCP • BIGQUERY RESULT",
      headline: rowSummary,
      author,
      nodePath,
      detailsHtml: `<pre class="json-pre">${escapeHtml(previewText)}</pre>`,
    };
  }

  if (name === "telemetry_analysis_agent") {
    const hasChart = Boolean(resp.chart_spec);
    const chartType = hasChart ? `${resp.chart_spec.sub_category}` : "None";
    return {
      badgeClass: "badge-agent-tool",
      badgeText: "ANALYST REPORT",
      headline: `Telemetry analysis completed (Chart: ${chartType})`,
      author,
      nodePath,
      detailsHtml: `<pre class="json-pre">${escapeHtml(JSON.stringify(resp, null, 2))}</pre>`,
    };
  }

  return {
    badgeClass: "badge-agent-tool",
    badgeText: "TOOL OUTPUT",
    headline: `Completed ${name}`,
    author,
    nodePath,
    detailsHtml: `<pre class="json-pre">${escapeHtml(JSON.stringify(resp, null, 2))}</pre>`,
  };
}

function createLeftPanelTurnElement(turnObj) {
  const section = document.createElement("article");
  section.className = "turn-block active-turn";
  section.id = turnObj.id;

  section.innerHTML = `
    <div class="turn-banner">
      <div class="turn-banner-left">
        <span class="turn-number-pill">REQUEST #${turnObj.number}</span>
        <span class="turn-query-preview" title="${escapeHtml(turnObj.query)}">${escapeHtml(turnObj.query)}</span>
      </div>
      <div class="turn-banner-metrics">
        <span class="metric-chip" data-role="step-count">0 Steps</span>
        <span class="metric-chip streaming" data-role="turn-status">⚡ Running Agent...</span>
      </div>
    </div>

    <div class="trace-section" data-section="steps">
      <div class="trace-header">
        <div class="trace-title-group">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#38BDF8" stroke-width="2.2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
          <h3 class="trace-title">Steps Taken for This Request</h3>
        </div>
        <button type="button" class="text-link-btn" data-action="toggle-all-steps">Expand / Collapse All</button>
      </div>
      <div class="steps-timeline" data-role="steps-timeline"></div>
    </div>

    <div class="response-section" data-section="response">
      <div class="response-card" data-role="response-card">
        <div class="response-header-row">
          <span class="response-author-badge">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
            Agent Response
          </span>
          <span class="step-node-path" data-role="response-author">Working...</span>
        </div>
        <div class="markdown-body" data-role="response-markdown">
          <p style="color: var(--text-secondary);">Processing your request through the Reasoning Engine...</p>
        </div>
      </div>

      <div data-role="jira-confirm-slot"></div>
      <div data-role="chart-artifact-slot"></div>
      <div data-role="analyst-deepdive-slot"></div>
    </div>
  `;

  const toggleAllBtn = section.querySelector('[data-action="toggle-all-steps"]');
  toggleAllBtn.addEventListener("click", () => {
    const cards = section.querySelectorAll(".step-card");
    const anyCollapsed = Array.from(cards).some((c) => !c.classList.contains("expanded"));
    cards.forEach((c) => c.classList.toggle("expanded", anyCollapsed));
  });

  applyViewModeToElement(section);
  return section;
}

function appendStepCardToDOM(turnEl, stepInfo, stepNumber) {
  const timeline = turnEl.querySelector('[data-role="steps-timeline"]');
  const card = document.createElement("div");
  card.className = `step-card${stepInfo.autoExpand ? " expanded" : ""}`;

  const tokenBadge = stepInfo.tokens
    ? `<span class="step-tokens">${stepInfo.tokens.toLocaleString()} tok</span>`
    : "";

  card.innerHTML = `
    <div class="step-summary-bar" role="button" tabindex="0" aria-expanded="${Boolean(stepInfo.autoExpand)}">
      <div class="step-left">
        <span class="step-idx">${stepNumber}</span>
        <span class="step-badge ${stepInfo.badgeClass}">${escapeHtml(stepInfo.badgeText)}</span>
        <span class="step-headline">${escapeHtml(stepInfo.headline)}</span>
      </div>
      <div class="step-right">
        <span class="step-node-path">${escapeHtml(stepInfo.nodePath || stepInfo.author)}</span>
        ${tokenBadge}
        <span class="step-chevron">▾</span>
      </div>
    </div>
    <div class="step-details-body">
      ${stepInfo.detailsHtml || ""}
    </div>
  `;

  const summaryBar = card.querySelector(".step-summary-bar");
  summaryBar.addEventListener("click", () => {
    const isExp = card.classList.toggle("expanded");
    summaryBar.setAttribute("aria-expanded", String(isExp));
  });
  summaryBar.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      summaryBar.click();
    }
  });

  timeline.appendChild(card);
}

function renderFinalResponseText(turnEl, turnObj) {
  const mdContainer = turnEl.querySelector('[data-role="response-markdown"]');
  const authorLabel = turnEl.querySelector('[data-role="response-author"]');
  const combinedText = turnObj.finalTextParts.map((p) => p.text).join("\n\n");
  const lastAuthor =
    turnObj.finalTextParts[turnObj.finalTextParts.length - 1]?.nodePath ||
    "telemetry_assistant_agent";

  authorLabel.textContent = lastAuthor;
  mdContainer.innerHTML = renderMarkdownToHtml(combinedText);

  const lower = combinedText.toLowerCase();
  const jiraSlot = turnEl.querySelector('[data-role="jira-confirm-slot"]');
  if (
    (lower.includes("jira") || lower.includes("cymbal group")) &&
    (lower.includes("confirm") || lower.includes("would you like") || lower.includes("file them"))
  ) {
    jiraSlot.innerHTML = `
      <div class="jira-action-banner">
        <div class="jira-banner-text">
          <strong>🎫 Change Ticket Approval Requested (Cymbal Group Jira)</strong>
          <span>Click to confirm and let <code>jira_agent</code> create the recommended Jira ticket(s).</span>
        </div>
        <button type="button" class="btn btn-jira-confirm" data-action="confirm-jira">
          ✅ Confirm &amp; Create Jira Ticket(s)
        </button>
      </div>
    `;
    jiraSlot.querySelector('[data-action="confirm-jira"]').addEventListener("click", () => {
      if (state.isStreaming) return;
      sendUserRequest("Yes, please go ahead and file the recommended Jira tickets in the Cymbal Group project.");
    });
  }
}

function renderChartArtifactInTurn(turnEl, filename, artMeta, analysisOutput) {
  const slot = turnEl.querySelector('[data-role="chart-artifact-slot"]');
  const chartTitle =
    (analysisOutput && analysisOutput.chart_spec && analysisOutput.chart_spec.title) ||
    filename;
  const chartSubCat =
    (analysisOutput && analysisOutput.chart_spec && analysisOutput.chart_spec.sub_category) ||
    "GCS CHART";

  const card = document.createElement("div");
  card.className = "chart-artifact-card";
  card.innerHTML = `
    <div class="chart-card-header">
      <div class="chart-card-title-wrap">
        <span class="chart-artifact-badge">🖼️ ${escapeHtml(chartSubCat)}</span>
        <span class="chart-card-title">${escapeHtml(chartTitle)}</span>
      </div>
      <div class="chart-card-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="zoom-chart">🔍 Expand Fullscreen</button>
        <a href="${escapeHtml(artMeta.url)}" download="${escapeHtml(filename)}" class="btn btn-secondary btn-sm">⬇ Download PNG</a>
      </div>
    </div>
    <div class="chart-image-frame" title="Click to expand chart">
      <img src="${escapeHtml(artMeta.url)}" alt="${escapeHtml(chartTitle)}" loading="eager" />
    </div>
    <div class="chart-card-footer">
      <span>GCS: ${escapeHtml(artMeta.gcs_uri)}</span>
      <span>User: ${escapeHtml(state.userId)}</span>
    </div>
  `;

  const openLightbox = () => {
    dom.lightboxTitle.textContent = chartTitle;
    dom.lightboxImg.src = artMeta.url;
    dom.lightboxDownloadLink.href = artMeta.url;
    dom.lightboxDownloadLink.download = filename;
    dom.lightboxGcsUri.textContent = artMeta.gcs_uri;
    dom.lightboxDialog.showModal();
  };

  card.querySelector('[data-action="zoom-chart"]').addEventListener("click", openLightbox);
  card.querySelector(".chart-image-frame").addEventListener("click", openLightbox);

  slot.appendChild(card);
}

function renderStructuredAnalystDeepDive(turnEl, analysis) {
  const slot = turnEl.querySelector('[data-role="analyst-deepdive-slot"]');
  if (!analysis || (!analysis.key_findings && !analysis.detailed_description && !analysis.supporting_data)) {
    return;
  }

  const keyFindingsHtml = Array.isArray(analysis.key_findings)
    ? `<ul>${analysis.key_findings.map((kf) => `<li>${renderInlineMarkdown(kf)}</li>`).join("")}</ul>`
    : "";

  const detailedHtml = analysis.detailed_description
    ? renderMarkdownToHtml(analysis.detailed_description)
    : "<p>No detailed narrative returned.</p>";

  const tableHtml = analysis.supporting_data
    ? renderMarkdownToHtml(analysis.supporting_data)
    : "<p>No supporting table returned.</p>";

  slot.innerHTML = `
    <div class="analyst-deepdive-card">
      <div class="deepdive-tabs-bar" role="tablist">
        <button type="button" class="deepdive-tab-btn active" data-tab="findings">📌 Key Findings (${(analysis.key_findings || []).length})</button>
        <button type="button" class="deepdive-tab-btn" data-tab="narrative">📖 Detailed Analyst Narrative</button>
        <button type="button" class="deepdive-tab-btn" data-tab="table">📋 Supporting Telemetry Table</button>
      </div>
      <div class="deepdive-panel active" data-panel="findings">
        <div class="markdown-body">${keyFindingsHtml}</div>
      </div>
      <div class="deepdive-panel" data-panel="narrative">
        <div class="markdown-body">${detailedHtml}</div>
      </div>
      <div class="deepdive-panel" data-panel="table">
        <div class="markdown-body">${tableHtml}</div>
      </div>
    </div>
  `;

  const tabBtns = slot.querySelectorAll(".deepdive-tab-btn");
  const panels = slot.querySelectorAll(".deepdive-panel");
  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      tabBtns.forEach((b) => b.classList.remove("active"));
      panels.forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const target = slot.querySelector(`[data-panel="${btn.dataset.tab}"]`);
      if (target) target.classList.add("active");
    });
  });
}

function addRightPanelUserHistoryCard(turnObj) {
  dom.userHistoryEmpty.style.display = "none";
  dom.userTurnCount.textContent = `${state.turns.length} Message${state.turns.length === 1 ? "" : "s"}`;

  const item = document.createElement("div");
  item.className = "user-request-item active";
  item.dataset.turnId = turnObj.id;
  const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

  item.innerHTML = `
    <div class="user-req-meta">
      <span>#${turnObj.number} • ${escapeHtml(state.userId)} • ${nowStr}</span>
      <span data-role="req-status">Running...</span>
    </div>
    <p class="user-req-text">${escapeHtml(turnObj.query)}</p>
  `;

  document.querySelectorAll(".user-request-item").forEach((el) => el.classList.remove("active"));
  dom.userRequestsList.prepend(item);

  item.addEventListener("click", () => {
    document.querySelectorAll(".user-request-item").forEach((el) => el.classList.remove("active"));
    item.classList.add("active");
    const targetTurn = document.getElementById(turnObj.id);
    if (targetTurn) {
      document.querySelectorAll(".turn-block").forEach((el) => el.classList.remove("active-turn"));
      targetTurn.classList.add("active-turn");
      targetTurn.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
}

function updateTurnMetricsBanner(turnObj, turnEl) {
  const stepCountChip = turnEl.querySelector('[data-role="step-count"]');
  stepCountChip.textContent = `${turnObj.steps.length} Step${turnObj.steps.length === 1 ? "" : "s"}`;
}

function finalizeTurnUI(turnObj, turnEl, elapsedSec) {
  const statusChip = turnEl.querySelector('[data-role="turn-status"]');
  statusChip.className = "metric-chip done";
  statusChip.textContent = `✓ Done in ${elapsedSec}s`;

  const rightCard = dom.userRequestsList.querySelector(`[data-turn-id="${turnObj.id}"]`);
  if (rightCard) {
    const reqStatus = rightCard.querySelector('[data-role="req-status"]');
    if (reqStatus) {
      reqStatus.textContent = `✓ ${turnObj.steps.length} steps (${elapsedSec}s)`;
    }
  }
}

function renderTurnError(turnEl, errorMsg) {
  const statusChip = turnEl.querySelector('[data-role="turn-status"]');
  if (statusChip) {
    statusChip.className = "metric-chip streaming";
    statusChip.textContent = `⚠ Error`;
  }
  const mdContainer = turnEl.querySelector('[data-role="response-markdown"]');
  if (mdContainer) {
    mdContainer.innerHTML = `<p style="color: var(--accent-rose);"><strong>Execution Error:</strong> ${escapeHtml(errorMsg)}</p>`;
  }
}

function applyViewModeFilter() {
  document.querySelectorAll(".turn-block").forEach((turnEl) => applyViewModeToElement(turnEl));
}

function applyViewModeToElement(turnEl) {
  const stepsSec = turnEl.querySelector('[data-section="steps"]');
  const respSec = turnEl.querySelector('[data-section="response"]');
  if (!stepsSec || !respSec) return;

  if (state.viewMode === "all") {
    stepsSec.style.display = "block";
    respSec.style.display = "flex";
  } else if (state.viewMode === "response") {
    stepsSec.style.display = "none";
    respSec.style.display = "flex";
  } else if (state.viewMode === "steps") {
    stepsSec.style.display = "block";
    respSec.style.display = "none";
  }
}

// ---------------------------------------------------------------------------
// Clean Markdown & Table Renderer
// ---------------------------------------------------------------------------
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderInlineMarkdown(text) {
  let out = escapeHtml(text);
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
}

function renderMarkdownToHtml(md) {
  if (!md) return "";
  const lines = md.replace(/\r\n/g, "\n").split("\n");
  const htmlParts = [];
  let inList = false;
  let tableRows = [];

  const flushList = () => {
    if (inList) {
      htmlParts.push("</ul>");
      inList = false;
    }
  };

  const flushTable = () => {
    if (tableRows.length === 0) return;
    const parsedRows = tableRows
      .filter((r) => !/^\|\s*[-:]+/.test(r.trim()))
      .map((r) =>
        r
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => renderInlineMarkdown(c.trim()))
      );
    if (parsedRows.length > 0) {
      const header = parsedRows[0];
      const body = parsedRows.slice(1);
      htmlParts.push(`
        <div class="data-table-wrap">
          <table class="telemetry-table">
            <thead><tr>${header.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
            <tbody>
              ${body
                .map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join("")}</tr>`)
                .join("")}
            </tbody>
          </table>
        </div>
      `);
    }
    tableRows = [];
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      flushList();
      tableRows.push(trimmed);
      continue;
    } else {
      flushTable();
    }

    if (!trimmed) {
      flushList();
      continue;
    }

    if (/^[-*]\s+/.test(trimmed)) {
      if (!inList) {
        htmlParts.push("<ul>");
        inList = true;
      }
      htmlParts.push(`<li>${renderInlineMarkdown(trimmed.replace(/^[-*]\s+/, ""))}</li>`);
      continue;
    }

    flushList();
    if (trimmed.startsWith("### ")) {
      htmlParts.push(`<h4>${renderInlineMarkdown(trimmed.slice(4))}</h4>`);
    } else if (trimmed.startsWith("## ")) {
      htmlParts.push(`<h3>${renderInlineMarkdown(trimmed.slice(3))}</h3>`);
    } else {
      htmlParts.push(`<p>${renderInlineMarkdown(trimmed)}</p>`);
    }
  }

  flushList();
  flushTable();
  return htmlParts.join("\n");
}
