(function () {
  "use strict";

  const state = {
    programs: [],
    program: null,
    courses: [],
    course: null,
    topics: [],
    brief: null,
    selectedTopic: 0,
    prompt: "",
    programRequest: 0,
    courseRequest: 0,
  };

  const $ = (id) => document.getElementById(id);

  const els = {
    programForm: $("program-form"),
    programInput: $("program-input"),
    programResults: $("program-results"),
    programPicker: $("program-picker"),
    programList: $("program-list"),
    programContext: $("program-context"),
    programHeading: $("program-heading"),
    programMeta: $("program-meta"),
    changeProgram: $("change-program"),
    coursesSection: $("courses-section"),
    courseList: $("course-list"),
    mainStatus: $("main-status"),
    courseView: $("course-view"),
    courseTitle: $("course-title"),
    courseMeta: $("course-meta"),
    topicsList: $("topics-list"),
    overviewText: $("overview-text"),
    referencesList: $("references-list"),
    promptText: $("prompt-text"),
    copyPrompt: $("copy-prompt"),
    openSyllabus: $("open-syllabus"),
    dialog: $("syllabus-dialog"),
    syllabusForm: $("syllabus-form"),
    syllabusCourseLabel: $("syllabus-course-label"),
    syllabusTitle: $("syllabus-title"),
    syllabusText: $("syllabus-text"),
    syllabusError: $("syllabus-error"),
    syllabusCancel: $("syllabus-cancel"),
    syllabusSubmit: $("syllabus-submit"),
  };

  const ICONS = {
    document:
      '<svg class="ref-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h6"/></svg>',
    pdf: '<svg class="ref-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 13h6M9 17h6"/></svg>',
    search:
      '<svg class="ref-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    check:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>',
  };

  const KIND_LABELS = {
    cmo_document: "Document",
    source_pdf: "External PDF",
    search: "Search",
    cmo_search: "Search",
  };

  async function api(path, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({}, opts.headers || {});
    if (opts.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    opts.headers = headers;
    const response = await fetch(path, opts);
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const message =
        (data && (data.error || data.detail)) || "Request failed (" + response.status + ")";
      throw new Error(typeof message === "string" ? message : JSON.stringify(message));
    }
    return data;
  }

  function setStatus(message, kind) {
    els.mainStatus.textContent = message;
    els.mainStatus.className = kind === "error" ? "error-state" : "empty-state";
    els.mainStatus.hidden = false;
    els.courseView.hidden = true;
  }

  function showCourseView() {
    els.mainStatus.hidden = true;
    els.courseView.hidden = false;
  }

  function closeProgramResults() {
    els.programResults.hidden = true;
    els.programResults.innerHTML = "";
    els.programInput.setAttribute("aria-expanded", "false");
  }

  function renderProgramResults(programs) {
    els.programResults.innerHTML = "";
    if (!programs.length) {
      const li = document.createElement("li");
      li.className = "empty-state";
      li.textContent = "No programs found. Try another program name.";
      els.programResults.appendChild(li);
    } else {
      programs.forEach((program) => {
        const li = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "program-option";
        button.setAttribute("role", "option");
        button.textContent = program.title;
        const meta = document.createElement("span");
        meta.className = "option-meta";
        meta.textContent = [program.cmo_reference, program.year].filter(Boolean).join(" · ");
        button.appendChild(meta);
        button.addEventListener("click", () => {
          selectProgram(program);
        });
        li.appendChild(button);
        els.programResults.appendChild(li);
      });
    }
    els.programResults.hidden = false;
    els.programInput.setAttribute("aria-expanded", "true");
  }

  async function searchPrograms(query) {
    const requestId = ++state.programRequest;
    try {
      const data = await api("/api/programs?q=" + encodeURIComponent(query || ""));
      if (requestId !== state.programRequest) return;
      state.programs = Array.isArray(data) ? data : [];
      renderProgramResults(state.programs);
    } catch (error) {
      if (requestId !== state.programRequest) return;
      renderProgramResults([]);
    }
  }

  function renderProgramList(programs) {
    els.programList.innerHTML = "";
    if (!programs.length) {
      const note = document.createElement("p");
      note.className = "meta";
      note.textContent = "No programs found. Search for a program above.";
      els.programList.appendChild(note);
      return;
    }
    programs.forEach((program) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "course-row";
      const title = document.createElement("span");
      title.textContent = program.title;
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = [program.cmo_reference, program.year].filter(Boolean).join(" · ");
      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", () => {
        selectProgram(program);
      });
      els.programList.appendChild(button);
    });
  }

  function renderProgramContext() {
    const program = state.program;
    if (!program) return;
    els.programHeading.textContent = program.title;
    els.programMeta.innerHTML = "";
    els.programMeta.appendChild(document.createTextNode("Based on " + program.cmo_reference + " · "));
    const link = document.createElement("a");
    link.href = program.document_url;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Open CMO";
    els.programMeta.appendChild(link);
  }

  async function resetToProgramPicker() {
    state.program = null;
    state.courses = [];
    state.course = null;
    state.topics = [];
    state.brief = null;
    els.programInput.value = "";
    els.programPicker.hidden = false;
    els.programContext.hidden = true;
    els.coursesSection.hidden = true;
    closeProgramResults();
    setStatus("Select your program to see its courses, topics, and study brief.");
    try {
      const programs = await api("/api/programs?limit=24");
      state.programs = Array.isArray(programs) ? programs : [];
      renderProgramList(state.programs);
      renderProgramResults(state.programs);
    } catch (error) {
      state.programs = [];
      renderProgramList([]);
    }
    els.programInput.focus();
  }

  function renderCourses() {
    els.courseList.innerHTML = "";
    if (!state.courses.length) {
      const note = document.createElement("p");
      note.className = "meta";
      note.textContent = "No courses extracted yet.";
      els.courseList.appendChild(note);
      return;
    }
    state.courses.forEach((course) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "course-row";
      button.setAttribute(
        "aria-current",
        state.course && state.course.id === course.id ? "true" : "false"
      );
      const title = document.createElement("span");
      title.textContent = course.course_title;
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = course.units ? course.units + " units" : "Units not listed";
      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", () => {
        selectCourse(course);
      });
      els.courseList.appendChild(button);
    });
  }

  function renderSyllabusContext(course) {
    els.programHeading.textContent = "Class syllabus";
    els.programMeta.textContent = "Started from " + course.course_title;
  }

  function renderCourseHeader() {
    const course = state.course;
    if (!course) return;
    els.courseTitle.textContent = course.course_title;
    const parts = [];
    if (course.cmo_reference) parts.push(course.cmo_reference);
    if (course.units) parts.push(course.units + " units");
    parts.push("Class Syllabus & Study Brief");
    els.courseMeta.textContent = parts.join(" · ");
  }

  function buildTopicPrompt(topicName) {
    const title = state.course ? state.course.course_title : "this course";
    return (
      "You are helping me study " +
      title +
      ", focusing on " +
      topicName +
      ". Start by asking me one diagnostic question about " +
      topicName +
      " to find out what I already know, then teach it with a concrete example and a short practice task."
    );
  }

  function renderTopics() {
    els.topicsList.innerHTML = "";
    if (!state.topics.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No topics yet. Upload a class syllabus to add topics for this course.";
      els.topicsList.appendChild(empty);
      return;
    }
    state.topics.forEach((topic, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "topic-option";
      button.setAttribute("aria-pressed", index === state.selectedTopic ? "true" : "false");
      const label = document.createElement("span");
      label.textContent = topic.topic_name;
      const check = document.createElement("span");
      check.className = "topic-check";
      check.setAttribute("aria-hidden", "true");
      if (index === state.selectedTopic) {
        check.innerHTML = ICONS.check;
      }
      button.appendChild(label);
      button.appendChild(check);
      button.addEventListener("click", () => {
        state.selectedTopic = index;
        state.prompt = buildTopicPrompt(topic.topic_name);
        renderTopics();
        els.promptText.textContent = state.prompt;
      });
      els.topicsList.appendChild(button);
    });
  }

  function renderReferences() {
    els.referencesList.innerHTML = "";
    const refs = (state.brief && state.brief.references) || [];
    if (!refs.length) {
      const li = document.createElement("li");
      li.className = "empty-state";
      li.textContent = "No references are available for this course yet.";
      els.referencesList.appendChild(li);
      return;
    }
    refs.forEach((ref) => {
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.className = "ref-link";
      link.href = ref.url;
      if (/^https?:/i.test(ref.url)) {
        link.target = "_blank";
        link.rel = "noopener";
      }
      const icon = document.createElement("span");
      icon.innerHTML =
        ref.kind === "source_pdf"
          ? ICONS.pdf
          : ref.kind === "search" || ref.kind === "cmo_search"
            ? ICONS.search
            : ICONS.document;
      const label = document.createElement("span");
      label.className = "ref-label";
      label.textContent = ref.label;
      const kind = document.createElement("span");
      kind.className = "ref-kind";
      kind.textContent = KIND_LABELS[ref.kind] || "Reference";
      link.appendChild(icon);
      link.appendChild(label);
      link.appendChild(kind);
      li.appendChild(link);
      els.referencesList.appendChild(li);
    });
  }

  function renderBrief() {
    const brief = state.brief;
    if (!brief) return;
    els.overviewText.textContent = brief.overview;
    renderReferences();
    els.promptText.textContent = state.prompt || brief.starter_prompt;
  }

  async function selectCourse(course) {
    const token = ++state.courseRequest;
    state.course = course;
    state.topics = [];
    state.brief = null;
    state.selectedTopic = 0;
    state.prompt = "";
    renderCourses();
    renderCourseHeader();
    setStatus("Loading course topics and study brief…");
    try {
      const [topicsData, brief] = await Promise.all([
        api("/api/courses/" + encodeURIComponent(course.id) + "/topics"),
        api("/api/courses/" + encodeURIComponent(course.id) + "/study-brief"),
      ]);
      if (token !== state.courseRequest) return;
      state.topics = (topicsData && topicsData.topics) || [];
      state.brief = brief;
      state.selectedTopic = state.topics.length ? 0 : -1;
      state.prompt = brief.starter_prompt || "";
      renderCourseHeader();
      renderTopics();
      renderBrief();
      showCourseView();
    } catch (error) {
      if (token !== state.courseRequest) return;
      setStatus("Could not load this course: " + error.message, "error");
    }
  }

  async function selectProgram(program) {
    state.program = program;
    state.courses = [];
    state.course = null;
    els.programInput.value = program.title;
    closeProgramResults();
    els.programPicker.hidden = true;
    els.programContext.hidden = false;
    els.coursesSection.hidden = false;
    renderProgramContext();
    renderCourses();
    setStatus("Loading courses from the CHED curriculum document…");
    try {
      const data = await api("/api/cmo/" + encodeURIComponent(program.id) + "/courses");
      state.courses = (data && data.courses) || [];
      renderCourses();
      if (!state.courses.length) {
        setStatus(
          "No courses were extracted from this CMO yet. Upload a class syllabus to start from a course, or choose another program."
        );
        return;
      }
      await selectCourse(state.courses[0]);
    } catch (error) {
      setStatus("Could not load courses for this program: " + error.message, "error");
    }
  }

  async function init() {
    try {
      const programs = await api("/api/programs?limit=24");
      state.programs = Array.isArray(programs) ? programs : [];
      renderProgramList(state.programs);
      setStatus("Select your program to see its courses, topics, and study brief.");
    } catch (error) {
      state.programs = [];
      renderProgramList([]);
      setStatus("Could not reach the program service: " + error.message, "error");
    }
  }

  // Program search interactions
  var debounceTimer = null;
  els.programInput.addEventListener("input", function () {
    window.clearTimeout(debounceTimer);
    const value = els.programInput.value.trim();
    debounceTimer = window.setTimeout(function () {
      searchPrograms(value);
    }, 250);
  });

  els.programInput.addEventListener("focus", function () {
    renderProgramResults(state.programs);
  });

  els.changeProgram.addEventListener("click", function () {
    resetToProgramPicker();
  });

  els.programForm.addEventListener("submit", function (event) {
    event.preventDefault();
    const first = state.programs[0];
    if (first) {
      selectProgram(first);
    } else {
      searchPrograms(els.programInput.value.trim());
    }
  });

  els.programInput.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      closeProgramResults();
    }
  });

  document.addEventListener("click", function (event) {
    if (!els.programForm.contains(event.target)) {
      closeProgramResults();
    }
  });

  // Copy prompt
  els.copyPrompt.addEventListener("click", async function () {
    const label = els.copyPrompt.querySelector("span");
    try {
      await navigator.clipboard.writeText(els.promptText.textContent.trim());
      if (label) {
        const original = label.textContent;
        label.textContent = "Copied";
        window.setTimeout(function () {
          label.textContent = original;
        }, 1600);
      }
    } catch (error) {
      if (label) label.textContent = "Press Ctrl+C";
    }
  });

  // Syllabus dialog
  els.openSyllabus.addEventListener("click", function () {
    els.syllabusCourseLabel.textContent = state.course
      ? "Course: " + state.course.course_title
      : "No course selected. SAGE will create a course from the syllabus metadata.";
    els.syllabusError.hidden = true;
    els.syllabusError.textContent = "";
    els.dialog.showModal();
    els.syllabusText.focus();
  });

  els.syllabusCancel.addEventListener("click", function () {
    els.dialog.close();
  });

  els.syllabusForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const text = els.syllabusText.value.trim();
    if (!text) {
      els.syllabusError.textContent = "Paste your class syllabus text first.";
      els.syllabusError.hidden = false;
      els.syllabusText.focus();
      return;
    }
    els.syllabusSubmit.disabled = true;
    els.syllabusError.hidden = true;
    try {
      const payload = {
        text: text,
        title: els.syllabusTitle.value.trim() || null,
      };
      if (state.course) {
        payload.course_id = state.course.id;
      }
      const result = await api("/api/syllabi", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      els.dialog.close();
      els.syllabusTitle.value = "";
      els.syllabusText.value = "";
      if (state.course) {
        await selectCourse(state.course);
      } else if (result && result.course) {
        state.courses = [result.course];
        state.course = result.course;
        closeProgramResults();
        els.programPicker.hidden = true;
        els.programContext.hidden = false;
        els.coursesSection.hidden = false;
        renderSyllabusContext(result.course);
        await selectCourse(result.course);
      }
    } catch (error) {
      els.syllabusError.textContent = "Could not save the syllabus: " + error.message;
      els.syllabusError.hidden = false;
    } finally {
      els.syllabusSubmit.disabled = false;
    }
  });

  init();
})();
