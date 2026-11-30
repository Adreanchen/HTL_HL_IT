(function () {
	"use strict";

	const THEME_STORAGE_KEY = "fll_studio_theme";
	const CUSTOM_VALUE = "__custom__";
	const MIN_W = 0.08;
	const MIN_H = 0.12;

	const ACTIVE_BTN_CLASSES = ["bg-blue-600", "text-white", "border-blue-600", "dark:bg-blue-600", "dark:text-white", "dark:border-blue-600"];
	const INACTIVE_BTN_CLASSES = ["bg-white", "text-slate-700", "border-slate-300", "dark:bg-slate-900", "dark:text-slate-300", "dark:border-slate-700"];

	// Theme Initialization (Dark Broadcast Studio default + Light mode toggle)
	const htmlEl = document.documentElement;
	const themeToggleBtn = document.getElementById("themeToggleBtn");
	const themeToggleIcon = document.getElementById("themeToggleIcon");
	const themeToggleLabel = document.getElementById("themeToggleLabel");

	function applyTheme(mode) {
		const isDark = mode !== "light";
		htmlEl.classList.toggle("dark", isDark);
		if (themeToggleIcon) themeToggleIcon.textContent = isDark ? "☀" : "🌙";
		if (themeToggleLabel) themeToggleLabel.textContent = isDark ? "Light" : "Dark";
		try {
			localStorage.setItem(THEME_STORAGE_KEY, isDark ? "dark" : "light");
		} catch (_) {}
	}

	let initialTheme = "dark";
	try {
		const saved = localStorage.getItem(THEME_STORAGE_KEY);
		if (saved === "light" || saved === "dark") initialTheme = saved;
	} catch (_) {}
	applyTheme(initialTheme);

	if (themeToggleBtn) {
		themeToggleBtn.addEventListener("click", function () {
			applyTheme(htmlEl.classList.contains("dark") ? "light" : "dark");
		});
	}

	// Auth & DOM refs
	const loginScreen = document.getElementById("loginScreen");
	const loginCard = document.getElementById("loginCard");
	const loginForm = document.getElementById("loginForm");
	const loginPassword = document.getElementById("loginPassword");
	const togglePasswordBtn = document.getElementById("togglePasswordBtn");
	const eyeOpenIcon = document.getElementById("eyeOpenIcon");
	const eyeClosedIcon = document.getElementById("eyeClosedIcon");
	const loginError = document.getElementById("loginError");
	const loginBtn = document.getElementById("loginBtn");
	const appShell = document.getElementById("appShell");
	const logoutBtn = document.getElementById("logoutBtn");

	const connStatus = document.getElementById("connStatus");
	const connDot = document.getElementById("connDot");
	const connLabel = document.getElementById("connLabel");
	const liveRedName = document.getElementById("liveRedName");
	const liveBlueName = document.getElementById("liveBlueName");
	const timerDigits = document.getElementById("timerDigits");
	const timerStage = document.getElementById("timerStage");
	const startBtn = document.getElementById("startBtn");
	const resetBtn = document.getElementById("resetBtn");
	const preCountToggle = document.getElementById("preCountToggle");

	const redSelect = document.getElementById("redSelect");
	const redCustomInput = document.getElementById("redCustomInput");
	const blueSelect = document.getElementById("blueSelect");
	const blueCustomInput = document.getElementById("blueCustomInput");
	const swapBtn = document.getElementById("swapBtn");
	const applyTeamsBtn = document.getElementById("applyTeamsBtn");
	const unsavedNote = document.getElementById("unsavedNote");

	const sourceStatusBadge = document.getElementById("sourceStatusBadge");
	const sourceSelect = document.getElementById("sourceSelect");
	const customSourceInput = document.getElementById("customSourceInput");
	const scanSourcesBtn = document.getElementById("scanSourcesBtn");
	const switchSourceBtn = document.getElementById("switchSourceBtn");

	const calibBadge = document.getElementById("calibBadge");
	const calibCoords = document.getElementById("calibCoords");
	const framingButtons = Array.from(document.querySelectorAll(".framing-btn"));
	const calibrateBtn = document.getElementById("calibrateBtn");
	const resetCalibBtn = document.getElementById("resetCalibBtn");
	const toggleLiveBtn = document.getElementById("toggleLiveBtn");
	const resetZoomBtn = document.getElementById("resetZoomBtn");

	const toggleRawFeedModeBtn = document.getElementById("toggleRawFeedModeBtn");
	const refreshRawBtn = document.getElementById("refreshRawBtn");
	const cropStage = document.getElementById("cropStage");
	const rawFrameImg = document.getElementById("rawFrameImg");
	const rawWaitingBanner = document.getElementById("rawWaitingBanner");
	const cropBoxLeft = document.getElementById("cropBoxLeft");
	const cropBoxRight = document.getElementById("cropBoxRight");
	const tabLeftBtn = document.getElementById("tabLeftBtn");
	const tabRightBtn = document.getElementById("tabRightBtn");
	const unsavedAreasNote = document.getElementById("unsavedAreasNote");
	const numX1 = document.getElementById("numX1");
	const numY1 = document.getElementById("numY1");
	const numX2 = document.getElementById("numX2");
	const numY2 = document.getElementById("numY2");
	const saveEditBtn = document.getElementById("saveEditBtn");

	const liveBox = document.getElementById("liveBox");
	const redStreamImg = document.getElementById("redStreamImg");
	const blueStreamImg = document.getElementById("blueStreamImg");

	const rosterDetails = document.getElementById("rosterDetails");
	const rosterCount = document.getElementById("rosterCount");
	const uploadTxtBtn = document.getElementById("uploadTxtBtn");
	const txtFileInput = document.getElementById("txtFileInput");
	const rosterTextarea = document.getElementById("rosterTextarea");
	const saveRosterBtn = document.getElementById("saveRosterBtn");
	const noticeEl = document.getElementById("notice");

	const rawRecordBtn = document.getElementById("rawRecordBtn");
	const rawRecordDot = document.getElementById("rawRecordDot");
	const rawRecordLabel = document.getElementById("rawRecordLabel");
	const rawRecordStatusEl = document.getElementById("rawRecordStatus");

	if (window.innerWidth >= 860 && rosterDetails) {
		rosterDetails.open = true;
	}

	let isAuthenticated = false;
	let csrfToken = "";
	let serverState = null;
	let timerAnchorMs = performance.now();
	let hasUnsavedTeams = false;
	let hasUnsavedAreas = false;
	let isEditingRoster = false;
	let resetConfirmUntilMs = 0;
	let noticeTimer = null;
	let ws = null;
	let wsReconnectTimer = null;
	let timerInterval = null;
	let pollInterval = null;
	let rawRecInterval = null;
	let sourcePollInterval = null;
	let rawRecInFlight = false;
	let sourceScanInFlight = false;
	let rawFeedMode = "live"; // "live" | "frozen"
	let knownCameraIds = null;
	let lastSourcesKey = "";

	let draftRois = {
		left: { x1: 0.0, y1: 0.0, x2: 0.5, y2: 1.0 },
		right: { x1: 0.5, y1: 0.0, x2: 1.0, y2: 1.0 },
	};
	let activeEditSide = "left";
	let dragSession = null;

	function setBtnActiveState(btn, isActive) {
		if (!btn) return;
		ACTIVE_BTN_CLASSES.forEach((c) => btn.classList.toggle(c, isActive));
		INACTIVE_BTN_CLASSES.forEach((c) => btn.classList.toggle(c, !isActive));
	}

	function notify(msg) {
		noticeEl.textContent = msg;
		noticeEl.classList.remove("opacity-0", "translate-y-2");
		noticeEl.classList.add("opacity-100", "translate-y-0");
		if (noticeTimer) clearTimeout(noticeTimer);
		noticeTimer = setTimeout(function () {
			noticeEl.classList.add("opacity-0", "translate-y-2");
			noticeEl.classList.remove("opacity-100", "translate-y-0");
		}, 2600);
	}

	function setConnectionState(mode) {
		connDot.classList.remove("bg-emerald-500", "bg-red-500", "bg-amber-500");
		if (mode === "live") {
			connDot.classList.add("bg-emerald-500");
			connLabel.textContent = "Live Sync";
		} else if (mode === "offline") {
			connDot.classList.add("bg-red-500");
			connLabel.textContent = "Offline";
		} else {
			connDot.classList.add("bg-amber-500");
			connLabel.textContent = "Syncing";
		}
	}

	function formatMMSS(sec) {
		const clamped = Math.max(0, Math.floor(sec));
		const m = Math.floor(clamped / 60);
		const s = clamped % 60;
		return m + ":" + String(s).padStart(2, "0");
	}

	function pct(val) {
		return Math.round((Number(val) || 0) * 100) + "%";
	}

	function clamp(v, lo, hi) {
		return Math.max(lo, Math.min(hi, v));
	}

	function cloneRois(rois) {
		const src = rois || {};
		const l = src.left || { x1: 0, y1: 0, x2: 0.5, y2: 1 };
		const r = src.right || { x1: 0.5, y1: 0, x2: 1, y2: 1 };
		return {
			left: { x1: Number(l.x1) || 0, y1: Number(l.y1) || 0, x2: Number(l.x2) || 0.5, y2: Number(l.y2) || 1 },
			right: { x1: Number(r.x1) || 0.5, y1: Number(r.y1) || 0, x2: Number(r.x2) || 1, y2: Number(r.y2) || 1 },
		};
	}

	function setUnsavedAreas(flag) {
		hasUnsavedAreas = Boolean(flag);
		if (unsavedAreasNote) {
			unsavedAreasNote.classList.toggle("hidden", !hasUnsavedAreas);
		}
	}

	// Whole-camera preview management (live stream or frozen snapshot)
	function updateRawFeedImage() {
		if (!isAuthenticated) return;
		const ts = Date.now();
		if (rawFeedMode === "live") {
			rawFrameImg.src = "/video-stream/raw/control?t=" + ts;
			toggleRawFeedModeBtn.textContent = "Freeze Frame";
		} else {
			rawFrameImg.src = "/api/raw-frame?t=" + ts;
			toggleRawFeedModeBtn.textContent = "Resume Live View";
		}
	}

	rawFrameImg.addEventListener("load", function () {
		if (rawFrameImg.naturalWidth > 0) {
			rawWaitingBanner.classList.add("hidden");
			rawFrameImg.classList.remove("hidden");
		}
	});

	rawFrameImg.addEventListener("error", function () {
		if (rawFeedMode === "frozen") {
			rawWaitingBanner.classList.remove("hidden");
		}
	});

	toggleRawFeedModeBtn.addEventListener("click", function () {
		rawFeedMode = rawFeedMode === "live" ? "frozen" : "live";
		updateRawFeedImage();
	});

	refreshRawBtn.addEventListener("click", function () {
		updateRawFeedImage();
	});

	// Camera & Video Source Hot-Plug Discovery
	function renderSourceStatus(active) {
		if (!active || !sourceStatusBadge) return;
		const res = Array.isArray(active.resolution) && active.resolution.length === 2
			? active.resolution[0] + "×" + active.resolution[1]
			: null;
		const parts = [active.label || active.id || "Unknown"];
		if (active.connected) {
			parts.push(res ? "Live " + res : "Connected");
		} else {
			parts.push("Waiting...");
		}
		sourceStatusBadge.textContent = parts.join(" · ");
		sourceStatusBadge.classList.toggle("text-emerald-600", Boolean(active.connected));
		sourceStatusBadge.classList.toggle("dark:text-emerald-400", Boolean(active.connected));
	}

	function populateSourcesDropdown(data) {
		const cameras = Array.isArray(data.cameras) ? data.cameras : [];
		const videos = Array.isArray(data.videos) ? data.videos : [];
		const active = data.active || {};

		// Detect newly plugged-in cameras
		const currentCamIds = cameras.map((c) => c.id);
		if (knownCameraIds !== null) {
			const newlyAdded = cameras.filter((c) => !knownCameraIds.includes(c.id));
			if (newlyAdded.length > 0) {
				notify("Camera detected: " + newlyAdded.map((c) => c.label).join(", "));
			}
		}
		knownCameraIds = currentCamIds;

		const key = JSON.stringify({ cameras: cameras, videos: videos, activeId: active.id });
		if (key === lastSourcesKey) {
			renderSourceStatus(active);
			return;
		}
		lastSourcesKey = key;

		const prevSelection = sourceSelect.value;
		const keepCustom = prevSelection === CUSTOM_VALUE;
		sourceSelect.innerHTML = "";

		if (cameras.length > 0) {
			const camGroup = document.createElement("optgroup");
			camGroup.label = "Connected Cameras";
			cameras.forEach(function (cam) {
				const opt = document.createElement("option");
				opt.value = cam.id;
				const suffix = cam.resolution ? " (" + cam.resolution + ")" : "";
				opt.textContent = cam.label + suffix + (cam.active ? " [Active]" : "");
				camGroup.appendChild(opt);
			});
			sourceSelect.appendChild(camGroup);
		}

		if (videos.length > 0) {
			const vidGroup = document.createElement("optgroup");
			vidGroup.label = "Recorded Videos (videos/)";
			videos.forEach(function (vid) {
				const opt = document.createElement("option");
				opt.value = vid.id;
				opt.textContent = vid.label + " (" + vid.sizeMb + " MB)";
				vidGroup.appendChild(opt);
			});
			sourceSelect.appendChild(vidGroup);
		}

		const customOpt = document.createElement("option");
		customOpt.value = CUSTOM_VALUE;
		customOpt.textContent = "Custom Path / RTSP Stream...";
		sourceSelect.appendChild(customOpt);

		const allValues = cameras.map((c) => c.id).concat(videos.map((v) => v.id));
		if (keepCustom) {
			sourceSelect.value = CUSTOM_VALUE;
		} else if (prevSelection && allValues.includes(prevSelection) && prevSelection !== active.id) {
			sourceSelect.value = prevSelection;
		} else if (active.id && allValues.includes(active.id)) {
			sourceSelect.value = active.id;
		} else if (active.id) {
			sourceSelect.value = CUSTOM_VALUE;
			customSourceInput.value = active.id;
		}
		customSourceInput.classList.toggle("hidden", sourceSelect.value !== CUSTOM_VALUE);
		renderSourceStatus(active);
	}

	async function fetchSources(notifyOnError) {
		if (!isAuthenticated || sourceScanInFlight) return;
		sourceScanInFlight = true;
		try {
			const res = await fetch("/api/sources", { cache: "no-store", credentials: "same-origin" });
			if (res.status === 401) return;
			const data = await res.json().catch(() => null);
			if (res.ok && data) {
				populateSourcesDropdown(data);
			}
		} catch (err) {
			if (notifyOnError) notify("Failed to scan sources");
		} finally {
			sourceScanInFlight = false;
		}
	}

	sourceSelect.addEventListener("change", function () {
		const isCustom = sourceSelect.value === CUSTOM_VALUE;
		customSourceInput.classList.toggle("hidden", !isCustom);
		if (isCustom) customSourceInput.focus();
	});

	scanSourcesBtn.addEventListener("click", async function () {
		scanSourcesBtn.disabled = true;
		await fetchSources(true);
		scanSourcesBtn.disabled = false;
		notify("Camera & video list refreshed");
	});

	switchSourceBtn.addEventListener("click", async function () {
		const chosen = sourceSelect.value === CUSTOM_VALUE
			? customSourceInput.value.trim()
			: sourceSelect.value.trim();
		if (!chosen) {
			notify("Select a camera or video source first");
			return;
		}
		switchSourceBtn.disabled = true;
		switchSourceBtn.textContent = "Switching...";
		try {
			const res = await apiPost("/api/sources/select", { source: chosen });
			if (res && res.active) {
				renderSourceStatus(res.active);
			}
			lastSourcesKey = "";
			await fetchSources(false);
			updateRawFeedImage();
			if (!liveBox.classList.contains("hidden")) {
				const ts = Date.now();
				redStreamImg.src = "/video-stream/red-team/control?t=" + ts;
				blueStreamImg.src = "/video-stream/blue-team/control?t=" + ts;
			}
			notify("Switched input to " + ((res && res.active && res.active.label) || chosen));
		} catch (err) {
			notify(err.message || "Could not switch source");
		} finally {
			switchSourceBtn.disabled = false;
			switchSourceBtn.textContent = "Switch Source";
		}
	});

	function getChosenTeam(selectEl, inputEl) {
		return selectEl.value === CUSTOM_VALUE ? inputEl.value.trim() : selectEl.value.trim();
	}

	function setChosenTeam(selectEl, inputEl, name, list) {
		if (list.includes(name)) {
			selectEl.value = name;
			inputEl.classList.add("hidden");
			inputEl.value = "";
		} else {
			selectEl.value = CUSTOM_VALUE;
			inputEl.classList.remove("hidden");
			inputEl.value = name || "";
		}
	}

	function buildOptions(selectEl, list) {
		selectEl.innerHTML = "";
		for (const item of list) {
			const opt = document.createElement("option");
			opt.value = item;
			opt.textContent = item;
			selectEl.appendChild(opt);
		}
		const custom = document.createElement("option");
		custom.value = CUSTOM_VALUE;
		custom.textContent = "Custom name...";
		selectEl.appendChild(custom);
	}

	function checkUnsavedTeams() {
		if (!serverState) return;
		const r = getChosenTeam(redSelect, redCustomInput);
		const b = getChosenTeam(blueSelect, blueCustomInput);
		const changed = (r && r !== serverState.teams.red) || (b && b !== serverState.teams.blue);
		hasUnsavedTeams = Boolean(changed);
		unsavedNote.classList.toggle("hidden", !hasUnsavedTeams);
	}

	function renderFramingMode(mode) {
		const active = mode || "ambient";
		framingButtons.forEach(function (btn) {
			setBtnActiveState(btn, btn.getAttribute("data-framing") === active);
		});
	}

	function renderCalibrationInfo(calib) {
		if (!calib || !calib.rois || !calib.rois.left || !calib.rois.right) return;
		const l = calib.rois.left;
		const r = calib.rois.right;
		calibBadge.textContent = calib.calibrated ? "Calibrated" : "Default 50/50";
		calibCoords.textContent =
			"Left: " + pct(l.x1) + "–" + pct(l.x2) + " x, " + pct(l.y1) + "–" + pct(l.y2) + " y  |  " +
			"Right: " + pct(r.x1) + "–" + pct(r.x2) + " x, " + pct(r.y1) + "–" + pct(r.y2) + " y";
		if (!hasUnsavedAreas && !dragSession) {
			draftRois = cloneRois(calib.rois);
			renderCropOverlay(true);
		}
	}

	function renderCropOverlay(syncInputs) {
		const applyBoxStyle = function (el, b, isSel) {
			el.style.left = (b.x1 * 100).toFixed(2) + "%";
			el.style.top = (b.y1 * 100).toFixed(2) + "%";
			el.style.width = ((b.x2 - b.x1) * 100).toFixed(2) + "%";
			el.style.height = ((b.y2 - b.y1) * 100).toFixed(2) + "%";
			el.classList.toggle("crop-box--selected", isSel);
		};

		applyBoxStyle(cropBoxLeft, draftRois.left, activeEditSide === "left");
		applyBoxStyle(cropBoxRight, draftRois.right, activeEditSide === "right");

		setBtnActiveState(tabLeftBtn, activeEditSide === "left");
		setBtnActiveState(tabRightBtn, activeEditSide === "right");

		if (syncInputs !== false) {
			const cur = draftRois[activeEditSide];
			numX1.value = (cur.x1 * 100).toFixed(1);
			numY1.value = (cur.y1 * 100).toFixed(1);
			numX2.value = (cur.x2 * 100).toFixed(1);
			numY2.value = (cur.y2 * 100).toFixed(1);
		}
	}

	function setupBoxDragging(boxEl, side) {
		boxEl.addEventListener("pointerdown", function (e) {
			e.preventDefault();
			e.stopPropagation();

			activeEditSide = side;
			const rect = cropStage.getBoundingClientRect();
			if (rect.width <= 0 || rect.height <= 0) return;

			const handleEl = e.target.closest(".crop-handle");
			const mode = handleEl ? handleEl.getAttribute("data-dir") : "move";
			const b = draftRois[side];

			dragSession = {
				pointerId: e.pointerId,
				side: side,
				mode: mode,
				stageRect: rect,
				startClientX: e.clientX,
				startClientY: e.clientY,
				orig: { x1: b.x1, y1: b.y1, x2: b.x2, y2: b.y2 },
			};

			try {
				boxEl.setPointerCapture(e.pointerId);
			} catch (_) {}
			renderCropOverlay(true);
		});

		boxEl.addEventListener("pointermove", function (e) {
			if (!dragSession || dragSession.pointerId !== e.pointerId) return;
			e.preventDefault();

			const dx = (e.clientX - dragSession.startClientX) / dragSession.stageRect.width;
			const dy = (e.clientY - dragSession.startClientY) / dragSession.stageRect.height;
			const o = dragSession.orig;
			const b = draftRois[dragSession.side];
			const m = dragSession.mode;

			if (m === "move") {
				const w = o.x2 - o.x1;
				const h = o.y2 - o.y1;
				b.x1 = clamp(o.x1 + dx, 0, 1 - w);
				b.y1 = clamp(o.y1 + dy, 0, 1 - h);
				b.x2 = b.x1 + w;
				b.y2 = b.y1 + h;
			} else {
				if (m.indexOf("w") !== -1) b.x1 = clamp(o.x1 + dx, 0, o.x2 - MIN_W);
				if (m.indexOf("e") !== -1) b.x2 = clamp(o.x2 + dx, o.x1 + MIN_W, 1);
				if (m.indexOf("n") !== -1) b.y1 = clamp(o.y1 + dy, 0, o.y2 - MIN_H);
				if (m.indexOf("s") !== -1) b.y2 = clamp(o.y2 + dy, o.y1 + MIN_H, 1);
			}
			setUnsavedAreas(true);
			renderCropOverlay(true);
		});

		const endDrag = function (e) {
			if (!dragSession || dragSession.pointerId !== e.pointerId) return;
			try {
				boxEl.releasePointerCapture(e.pointerId);
			} catch (_) {}
			dragSession = null;
		};

		boxEl.addEventListener("pointerup", endDrag);
		boxEl.addEventListener("pointercancel", endDrag);
	}

	setupBoxDragging(cropBoxLeft, "left");
	setupBoxDragging(cropBoxRight, "right");

	function onNumericInputChange() {
		const b = draftRois[activeEditSide];
		const x1 = clamp((parseFloat(numX1.value) || 0) / 100, 0, 0.92);
		const y1 = clamp((parseFloat(numY1.value) || 0) / 100, 0, 0.88);
		const x2 = clamp((parseFloat(numX2.value) || 100) / 100, x1 + MIN_W, 1);
		const y2 = clamp((parseFloat(numY2.value) || 100) / 100, y1 + MIN_H, 1);
		b.x1 = x1;
		b.y1 = y1;
		b.x2 = x2;
		b.y2 = y2;
		setUnsavedAreas(true);
		renderCropOverlay(false);
	}

	numX1.addEventListener("input", onNumericInputChange);
	numY1.addEventListener("input", onNumericInputChange);
	numX2.addEventListener("input", onNumericInputChange);
	numY2.addEventListener("input", onNumericInputChange);

	tabLeftBtn.addEventListener("click", function () {
		activeEditSide = "left";
		renderCropOverlay(true);
	});

	tabRightBtn.addEventListener("click", function () {
		activeEditSide = "right";
		renderCropOverlay(true);
	});

	function applySnapshot(data) {
		if (!data || !data.teams || !data.timer) return;

		const prevListStr = serverState ? JSON.stringify(serverState.teamList) : "";
		const nextListStr = JSON.stringify(data.teamList || []);
		const listChanged = prevListStr !== nextListStr;

		serverState = data;
		timerAnchorMs = performance.now();

		liveRedName.textContent = data.teams.red || "Red Team";
		liveBlueName.textContent = data.teams.blue || "Blue Team";
		preCountToggle.checked = Boolean(data.timer.preCountEnabled);

		const list = Array.isArray(data.teamList) ? data.teamList : [];
		rosterCount.textContent = list.length + (list.length === 1 ? " team" : " teams");

		if (listChanged) {
			const draftRed = hasUnsavedTeams ? getChosenTeam(redSelect, redCustomInput) : data.teams.red;
			const draftBlue = hasUnsavedTeams ? getChosenTeam(blueSelect, blueCustomInput) : data.teams.blue;

			buildOptions(redSelect, list);
			buildOptions(blueSelect, list);

			setChosenTeam(redSelect, redCustomInput, draftRed || data.teams.red, list);
			setChosenTeam(blueSelect, blueCustomInput, draftBlue || data.teams.blue, list);

			if (!isEditingRoster) {
				rosterTextarea.value = list.join("\n");
			}
		} else if (!hasUnsavedTeams) {
			setChosenTeam(redSelect, redCustomInput, data.teams.red, list);
			setChosenTeam(blueSelect, blueCustomInput, data.teams.blue, list);
		}

		renderFramingMode(data.videoWallFraming || "ambient");
		if (data.calibration) {
			renderCalibrationInfo(data.calibration);
		}

		checkUnsavedTeams();
		renderTimer();
	}

	function computeTimerView() {
		if (!serverState || !serverState.timer) {
			return { digits: "2:30", stage: "Ready", tone: "neutral", alert: false, active: false };
		}

		const t = serverState.timer;
		const mainDur = Number(t.duration) || 150;
		const preDur = t.preCountEnabled ? (Number(t.preCountDuration) || 10) : 0;

		if (t.status !== "running") {
			return { digits: formatMMSS(mainDur), stage: "Ready", tone: "neutral", alert: false, active: false };
		}

		const elapsed = Math.max(0, Number(t.elapsed) || 0) + (performance.now() - timerAnchorMs) / 1000;

		if (t.preCountEnabled && elapsed < preDur) {
			const rem = Math.max(1, Math.ceil(preDur - elapsed));
			return {
				digits: "0:" + String(rem).padStart(2, "0"),
				stage: "Pre-Countdown",
				tone: "alert",
				alert: true,
				active: true,
			};
		}

		const mainElapsed = t.preCountEnabled ? elapsed - preDur : elapsed;
		if (mainElapsed < mainDur) {
			const rem = Math.max(1, Math.ceil(mainDur - mainElapsed));
			const endgame = rem <= 10;
			return {
				digits: formatMMSS(rem),
				stage: endgame ? "Endgame" : "Match in Progress",
				tone: endgame ? "alert" : "active",
				alert: endgame,
				active: true,
			};
		}

		return { digits: "0:00", stage: "Match Ended", tone: "alert", alert: true, active: false };
	}

	function renderTimer() {
		const v = computeTimerView();
		timerDigits.textContent = v.digits;
		timerDigits.classList.toggle("text-red-500", v.alert);
		timerDigits.classList.toggle("dark:text-red-400", v.alert);
		timerDigits.classList.toggle("text-slate-900", !v.alert);
		timerDigits.classList.toggle("dark:text-white", !v.alert);

		timerStage.textContent = v.stage;
		timerStage.className = "rounded-full border px-2.5 py-1 text-xs font-semibold ";
		if (v.tone === "active") {
			timerStage.className += "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-400";
		} else if (v.tone === "alert") {
			timerStage.className += "border-red-300 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/60 dark:text-red-400";
		} else {
			timerStage.className += "border-slate-200 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300";
		}

		startBtn.disabled = v.active;
		startBtn.textContent = v.active ? "Running..." : "Start Match";

		const now = performance.now();
		if (resetConfirmUntilMs > 0 && now >= resetConfirmUntilMs) {
			resetConfirmUntilMs = 0;
			resetBtn.textContent = "Reset";
			resetBtn.classList.remove("bg-red-600", "text-white", "border-red-600");
		}
	}

	async function apiPost(path, payload) {
		if (!isAuthenticated) throw new Error("Not authenticated");
		const headers = { "X-CSRF-Token": csrfToken };
		const opts = { method: "POST", credentials: "same-origin", headers: headers };
		if (payload !== undefined) {
			headers["Content-Type"] = "application/json";
			opts.body = JSON.stringify(payload);
		}
		const res = await fetch(path, opts);
		if (res.status === 401) {
			lockUI("Session expired — please sign in again");
			throw new Error("Session expired");
		}
		if (!res.ok) {
			let detail = "Request failed";
			try {
				const err = await res.json();
				if (err && err.detail) detail = err.detail;
			} catch (_) {}
			throw new Error(detail);
		}
		const snap = await res.json();
		if (snap && snap.teams) {
			applySnapshot(snap);
		}
		return snap;
	}

	async function pollState() {
		if (!isAuthenticated) return;
		try {
			const res = await fetch("/api/state", { cache: "no-store", credentials: "same-origin" });
			if (res.ok) {
				const snap = await res.json();
				applySnapshot(snap);
				if (!ws || ws.readyState !== WebSocket.OPEN) {
					setConnectionState("live");
				}
			}
		} catch (_) {
			if (!ws || ws.readyState !== WebSocket.OPEN) {
				setConnectionState("offline");
			}
		}
	}

	function connectWS() {
		if (!isAuthenticated) return;
		if (wsReconnectTimer) {
			clearTimeout(wsReconnectTimer);
			wsReconnectTimer = null;
		}
		const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
		try {
			ws = new WebSocket(proto + "//" + window.location.host + "/ws");
		} catch (_) {
			if (isAuthenticated) wsReconnectTimer = setTimeout(connectWS, 2000);
			return;
		}

		ws.onopen = function () {
			setConnectionState("live");
		};
		ws.onmessage = function (ev) {
			try {
				applySnapshot(JSON.parse(ev.data));
			} catch (_) {}
		};
		ws.onclose = function () {
			setConnectionState("offline");
			if (isAuthenticated) wsReconnectTimer = setTimeout(connectWS, 1500);
		};
		ws.onerror = function () {
			try { ws.close(); } catch (_) {}
		};
	}

	// Raw Recording Controls
	function formatDuration(seconds) {
		const total = Math.max(0, Math.floor(Number(seconds) || 0));
		return String(Math.floor(total / 60)).padStart(2, "0") + ":" + String(total % 60).padStart(2, "0");
	}

	function shortFileName(filePath) {
		return filePath ? String(filePath).split(/[\\/]/).pop() : "";
	}

	function renderRawRecStatus(data) {
		if (!data || typeof data !== "object" || !rawRecordBtn || !rawRecordStatusEl) return;
		const isRec = Boolean(data.recording);
		const fileName = shortFileName(data.file);
		const duration = formatDuration(data.duration_seconds);
		const frames = Number.isFinite(data.frames_written) ? data.frames_written : 0;
		const err = data.error ? String(data.error) : "";

		rawRecordBtn.setAttribute("aria-pressed", isRec ? "true" : "false");
		rawRecordBtn.classList.toggle("raw-rec-pulse", isRec);
		rawRecordBtn.classList.toggle("bg-red-600", isRec);
		rawRecordBtn.classList.toggle("text-white", isRec);
		rawRecordBtn.classList.toggle("dark:bg-red-600", isRec);
		rawRecordBtn.classList.toggle("dark:text-white", isRec);
		rawRecordDot.classList.toggle("bg-white", isRec);
		rawRecordDot.classList.toggle("bg-red-500", !isRec);
		rawRecordLabel.textContent = isRec ? "Stop Raw Video" : "Record Raw Video";

		if (isRec) {
			rawRecordStatusEl.textContent =
				"REC " + duration + (fileName ? " · " + fileName : "") + " (" + frames + " frames)" + (err ? " · Error: " + err : "");
		} else if (err) {
			rawRecordStatusEl.textContent = "Error: " + err + (fileName ? " · " + fileName : "");
		} else if (fileName) {
			rawRecordStatusEl.textContent = "Saved " + fileName + " (" + duration + ", " + frames + " frames)";
		} else {
			rawRecordStatusEl.textContent = "Raw capture idle (00:00)";
		}
	}

	async function fetchRawRecStatus() {
		if (!isAuthenticated || rawRecInFlight || document.hidden) return;
		try {
			const res = await fetch("/api/raw-recording/status", { cache: "no-store", credentials: "same-origin" });
			if (res.status === 401) return;
			const data = await res.json().catch(() => null);
			if (res.ok && data && !rawRecInFlight) renderRawRecStatus(data);
		} catch (_) {}
	}

	if (rawRecordBtn) {
		rawRecordBtn.addEventListener("click", async function () {
			if (rawRecInFlight) return;
			rawRecInFlight = true;
			rawRecordBtn.disabled = true;
			try {
				const data = await apiPost("/api/raw-recording/toggle");
				renderRawRecStatus(data);
			} catch (err) {
				notify(err.message || "Recording request failed");
			} finally {
				rawRecInFlight = false;
				rawRecordBtn.disabled = false;
			}
		});
	}

	// Event Listeners
	startBtn.addEventListener("click", async function () {
		try {
			await apiPost("/api/timer/start", { preCountEnabled: preCountToggle.checked });
			notify("Match timer started");
		} catch (err) {
			notify(err.message);
		}
	});

	resetBtn.addEventListener("click", async function () {
		const v = computeTimerView();
		const now = performance.now();
		if (v.active && now > resetConfirmUntilMs) {
			resetConfirmUntilMs = now + 2600;
			resetBtn.textContent = "Confirm Reset";
			resetBtn.classList.add("bg-red-600", "text-white", "border-red-600");
			return;
		}
		resetConfirmUntilMs = 0;
		resetBtn.textContent = "Reset";
		resetBtn.classList.remove("bg-red-600", "text-white", "border-red-600");
		try {
			await apiPost("/api/timer/reset");
			notify("Timer and camera zoom reset");
		} catch (err) {
			notify(err.message);
		}
	});

	preCountToggle.addEventListener("change", async function () {
		try {
			await apiPost("/api/timer/settings", { preCountEnabled: preCountToggle.checked });
		} catch (err) {
			notify(err.message);
		}
	});

	redSelect.addEventListener("change", function () {
		redCustomInput.classList.toggle("hidden", redSelect.value !== CUSTOM_VALUE);
		if (redSelect.value === CUSTOM_VALUE) redCustomInput.focus();
		checkUnsavedTeams();
	});

	blueSelect.addEventListener("change", function () {
		blueCustomInput.classList.toggle("hidden", blueSelect.value !== CUSTOM_VALUE);
		if (blueSelect.value === CUSTOM_VALUE) blueCustomInput.focus();
		checkUnsavedTeams();
	});

	redCustomInput.addEventListener("input", checkUnsavedTeams);
	blueCustomInput.addEventListener("input", checkUnsavedTeams);

	applyTeamsBtn.addEventListener("click", async function () {
		const r = getChosenTeam(redSelect, redCustomInput) || "Red Team";
		const b = getChosenTeam(blueSelect, blueCustomInput) || "Blue Team";
		try {
			hasUnsavedTeams = false;
			unsavedNote.classList.add("hidden");
			await apiPost("/api/teams", { red: r, blue: b });
			notify("Teams updated on Video Wall");
		} catch (err) {
			notify(err.message);
		}
	});

	swapBtn.addEventListener("click", async function () {
		try {
			hasUnsavedTeams = false;
			unsavedNote.classList.add("hidden");
			await apiPost("/api/teams/swap");
			notify("Swapped Red and Blue teams");
		} catch (err) {
			notify(err.message);
		}
	});

	framingButtons.forEach(function (btn) {
		btn.addEventListener("click", async function () {
			const mode = btn.getAttribute("data-framing");
			try {
				await apiPost("/api/video-wall/framing", { mode: mode });
				notify("Video Wall framing: " + btn.textContent);
			} catch (err) {
				notify(err.message);
			}
		});
	});

	calibrateBtn.addEventListener("click", async function () {
		calibrateBtn.disabled = true;
		try {
			setUnsavedAreas(false);
			const snap = await apiPost("/api/calibrate-tables");
			if (snap.calibration) {
				draftRois = cloneRois(snap.calibration.rois);
				renderCropOverlay(true);
			}
			notify("Drive areas auto-detected and locked");
		} catch (err) {
			notify(err.message);
		} finally {
			calibrateBtn.disabled = false;
		}
	});

	saveEditBtn.addEventListener("click", async function () {
		saveEditBtn.disabled = true;
		try {
			setUnsavedAreas(false);
			await apiPost("/api/calibrate-tables/manual", draftRois);
			notify("Robot drive areas saved");
		} catch (err) {
			notify(err.message);
		} finally {
			saveEditBtn.disabled = false;
		}
	});

	resetCalibBtn.addEventListener("click", async function () {
		try {
			setUnsavedAreas(false);
			const snap = await apiPost("/api/calibrate-tables/reset");
			if (snap.calibration) {
				draftRois = cloneRois(snap.calibration.rois);
				renderCropOverlay(true);
			}
			notify("Reset drive areas to 50/50 split");
		} catch (err) {
			notify(err.message);
		}
	});

	toggleLiveBtn.addEventListener("click", function () {
		const willShow = liveBox.classList.contains("hidden");
		liveBox.classList.toggle("hidden", !willShow);
		toggleLiveBtn.textContent = willShow ? "Hide Tracker Streams" : "Tracker Streams";
		if (willShow) {
			const ts = Date.now();
			redStreamImg.src = "/video-stream/red-team/control?t=" + ts;
			blueStreamImg.src = "/video-stream/blue-team/control?t=" + ts;
		} else {
			redStreamImg.removeAttribute("src");
			blueStreamImg.removeAttribute("src");
		}
	});

	resetZoomBtn.addEventListener("click", async function () {
		try {
			await apiPost("/api/tracking/reset");
			notify("Camera zoom reset to full table");
		} catch (err) {
			notify(err.message);
		}
	});

	uploadTxtBtn.addEventListener("click", function () {
		txtFileInput.click();
	});

	txtFileInput.addEventListener("change", async function (e) {
		const file = e.target.files && e.target.files[0];
		if (!file) return;
		try {
			const text = await file.text();
			isEditingRoster = false;
			const snap = await apiPost("/api/team-list", { text: text });
			rosterTextarea.value = (snap.teamList || []).join("\n");
			notify("Loaded " + snap.teamList.length + " teams");
		} catch (err) {
			notify(err.message);
		} finally {
			txtFileInput.value = "";
		}
	});

	rosterTextarea.addEventListener("focus", function () {
		isEditingRoster = true;
	});

	rosterTextarea.addEventListener("blur", function () {
		isEditingRoster = false;
	});

	saveRosterBtn.addEventListener("click", async function () {
		try {
			isEditingRoster = false;
			const snap = await apiPost("/api/team-list", { text: rosterTextarea.value || "" });
			rosterTextarea.value = (snap.teamList || []).join("\n");
			notify("Saved " + snap.teamList.length + " teams");
		} catch (err) {
			notify(err.message);
		}
	});

	function unlockUI(token) {
		isAuthenticated = true;
		csrfToken = token || "";
		loginScreen.classList.add("hidden");
		appShell.classList.remove("hidden");
		pollState();
		fetchRawRecStatus();
		fetchSources(false);
		updateRawFeedImage();
		connectWS();
		if (!timerInterval) timerInterval = setInterval(renderTimer, 100);
		if (!pollInterval) pollInterval = setInterval(pollState, 2500);
		if (!rawRecInterval) rawRecInterval = setInterval(fetchRawRecStatus, 1000);
		if (!sourcePollInterval) {
			sourcePollInterval = setInterval(function () {
				if (!document.hidden && isAuthenticated) fetchSources(false);
			}, 4000);
		}
	}

	function lockUI(errorMsg) {
		isAuthenticated = false;
		csrfToken = "";
		knownCameraIds = null;
		lastSourcesKey = "";
		if (ws) {
			try { ws.close(); } catch (_) {}
			ws = null;
		}
		if (wsReconnectTimer) {
			clearTimeout(wsReconnectTimer);
			wsReconnectTimer = null;
		}
		if (timerInterval) {
			clearInterval(timerInterval);
			timerInterval = null;
		}
		if (pollInterval) {
			clearInterval(pollInterval);
			pollInterval = null;
		}
		if (rawRecInterval) {
			clearInterval(rawRecInterval);
			rawRecInterval = null;
		}
		if (sourcePollInterval) {
			clearInterval(sourcePollInterval);
			sourcePollInterval = null;
		}
		redStreamImg.removeAttribute("src");
		blueStreamImg.removeAttribute("src");
		rawFrameImg.removeAttribute("src");
		rawWaitingBanner.classList.remove("hidden");

		appShell.classList.add("hidden");
		loginScreen.classList.remove("hidden");
		loginPassword.value = "";
		if (errorMsg) {
			loginError.textContent = errorMsg;
			loginError.classList.remove("hidden");
		} else {
			loginError.classList.add("hidden");
		}
		setTimeout(function () {
			loginPassword.focus();
		}, 60);
	}

	togglePasswordBtn.addEventListener("click", function () {
		const isPassword = loginPassword.type === "password";
		loginPassword.type = isPassword ? "text" : "password";
		togglePasswordBtn.title = isPassword ? "Hide password" : "Show password";
		eyeOpenIcon.classList.toggle("hidden", isPassword);
		eyeClosedIcon.classList.toggle("hidden", !isPassword);
	});

	loginForm.addEventListener("submit", async function (e) {
		e.preventDefault();
		const pwd = loginPassword.value;
		if (!pwd) return;

		loginBtn.disabled = true;
		try {
			const res = await fetch("/api/auth/login", {
				method: "POST",
				credentials: "same-origin",
				headers: { "Content-Type": "application/json" },
				body: JSON.stringify({ password: pwd }),
			});
			const data = await res.json().catch(() => ({}));
			if (res.ok && data.authenticated) {
				loginError.classList.add("hidden");
				unlockUI(data.csrfToken);
			} else {
				loginError.textContent = data.detail || "Invalid password";
				loginError.classList.remove("hidden");
				loginCard.classList.remove("shake");
				void loginCard.offsetWidth;
				loginCard.classList.add("shake");
				loginPassword.select();
			}
		} catch (_) {
			loginError.textContent = "Server unreachable";
			loginError.classList.remove("hidden");
		} finally {
			loginBtn.disabled = false;
		}
	});

	logoutBtn.addEventListener("click", async function () {
		try {
			await fetch("/api/auth/logout", {
				method: "POST",
				credentials: "same-origin",
				headers: { "X-CSRF-Token": csrfToken },
			});
		} catch (_) {}
		lockUI();
	});

	document.addEventListener("visibilitychange", function () {
		if (!document.hidden && isAuthenticated) {
			pollState();
			fetchRawRecStatus();
			fetchSources(false);
			connectWS();
		}
	});

	// Check existing server session on load
	(async function bootstrapSession() {
		try {
			const res = await fetch("/api/auth/me", { cache: "no-store", credentials: "same-origin" });
			const data = await res.json().catch(() => ({}));
			if (res.ok && data.authenticated) {
				unlockUI(data.csrfToken);
				return;
			}
		} catch (_) {}
		lockUI();
	})();
})();
