// ============================================================
// 直播环节时钟 - 核心逻辑
// ============================================================

// ========== 环节配置 ==========
const STAGES = [
  {
    id: 1,
    name: '引流阶段',
    duration: 30 * 60, // 30分钟（秒）
    icon: '🔥',
    color: '#ff7675',
    tips: ['💃 手势舞持续跳不停', '👍 关注 + 点赞 + 评论数据', '🔥 引导互动活跃气氛'],
    voiceText: '现在进入引流阶段，持续跳手势舞，引导点赞和评论'
  },
  {
    id: 2,
    name: '承接阶段',
    duration: 30 * 60, // 30分钟
    icon: '💎',
    color: '#74b9ff',
    tips: ['💃 降低手势舞频率', '💡 引导加粉丝团灯牌', '👥 引导加入粉丝群'],
    voiceText: '现在进入承接阶段，降低手势舞频率，引导加灯牌和粉丝群'
  },
  {
    id: 3,
    name: 'PK阶段',
    duration: 30 * 60, // 30分钟
    icon: '⚔️',
    color: '#ff6b6b',
    tips: ['⚔️ PK进行中！', '⏸ 间隔5分钟感谢聊天', '🎯 冲刺拉票加油'],
    voiceText: '现在进入PK阶段，PK中间要间隔5分钟感谢和聊聊天'
  },
  {
    id: 4,
    name: '聊天阶段',
    duration: 30 * 60, // 30分钟
    icon: '💬',
    color: '#a29bfe',
    tips: ['💃 手势舞 + 聊天互动', '🗣 多和粉丝聊天', '🎵 放轻松享受直播'],
    voiceText: '现在进入聊天阶段，继续手势舞和聊天'
  },
  {
    id: 5,
    name: 'PK阶段',
    duration: 30 * 60, // 30分钟
    icon: '⚔️',
    color: '#ff6b6b',
    tips: ['⚔️ 再次PK！加油！', '⏸ 间隔5分钟感谢聊天', '🏆 冲刺最后阶段'],
    voiceText: '现在进入第二轮PK阶段，加油冲刺'
  },
  {
    id: 6,
    name: '感谢阶段',
    duration: 30 * 60, // 30分钟
    icon: '🎉',
    color: '#fdcb6e',
    tips: ['🙏 感谢所有粉丝支持', '📢 预告下一场直播', '💡 提醒加粉丝群卡灯牌'],
    voiceText: '现在进入感谢阶段，感谢粉丝支持，预告下一场直播，提醒加粉丝群和卡灯牌'
  }
];

// PK阶段中间休息提示（每5分钟休息1分钟）
const PK_REST_INTERVAL = 5 * 60; // 每5分钟（秒）
const PK_REST_DURATION = 60; // 休息1分钟（秒）

// ========== 状态管理 ==========
const state = {
  isRunning: false,
  isPaused: false,
  isFinished: false,
  totalSeconds: 3 * 60 * 60, // 3小时总秒数
  currentStageIndex: 0,
  stageElapsed: 0, // 当前环节已过秒数
  timerInterval: null,
  voiceEnabled: true,
  hasTriggeredRest: false, // 防止PK休息重复触发
  isInRest: false,
  restTimer: 0
};

// ========== DOM 引用 ==========
const $ = (id) => document.getElementById(id);
const dom = {
  timerDisplay: $('timerDisplay'),
  stageBadge: $('stageBadge'),
  currentStageName: $('currentStageName'),
  stageTimeRemaining: $('stageTimeRemaining'),
  progressFill: $('progressFill'),
  stageTips: $('stageTips'),
  timelineStages: $('timelineStages'),
  startBtn: $('startBtn'),
  pauseBtn: $('pauseBtn'),
  resetBtn: $('resetBtn'),
  testBtn: $('testBtn'),
  fullscreenBtn: $('fullscreenBtn'),
  container: document.querySelector('.container'),
  voiceToggle: document.querySelector('.voice-toggle')
};

// ========== 工具函数 ==========
function formatTime(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function formatShortTime(seconds) {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function speak(text) {
  if (!state.voiceEnabled) return;
  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = 'zh-CN';
    utterance.rate = 1.0;
    utterance.pitch = 1.0;
    utterance.volume = 1.0;
    window.speechSynthesis.speak(utterance);
  }
}

function showNotification(title, sub, icon) {
  const existing = document.querySelector('.notification');
  if (existing) existing.remove();

  const notif = document.createElement('div');
  notif.className = 'notification';
  notif.innerHTML = `
    <div class="notification-icon">${icon}</div>
    <div class="notification-title">${title}</div>
    <div class="notification-sub">${sub}</div>
  `;
  document.body.appendChild(notif);

  requestAnimationFrame(() => {
    notif.classList.add('show');
  });

  setTimeout(() => {
    notif.classList.remove('show');
    setTimeout(() => notif.remove(), 500);
  }, 3000);
}

// ========== 核心逻辑 ==========

function initTimeline() {
  dom.timelineStages.innerHTML = '';
  STAGES.forEach((stage, index) => {
    const el = document.createElement('div');
    el.className = 'timeline-stage';
    el.dataset.index = index;
    el.style.color = stage.color;
    el.textContent = `${stage.icon} ${stage.name}`;
    dom.timelineStages.appendChild(el);
  });
  updateTimeline();
}

function updateTimeline() {
  const items = dom.timelineStages.querySelectorAll('.timeline-stage');
  items.forEach((item, index) => {
    item.classList.remove('active', 'passed');
    if (index < state.currentStageIndex) {
      item.classList.add('passed');
    } else if (index === state.currentStageIndex) {
      item.classList.add('active');
    }
  });
}

function updateDisplay() {
  const stage = STAGES[state.currentStageIndex];

  dom.timerDisplay.textContent = formatTime(getRemainingTotal());
  dom.timerDisplay.style.color = stage.color;

  dom.stageBadge.textContent = `${stage.icon} ${stage.name}`;
  dom.stageBadge.style.color = stage.color;
  dom.stageBadge.style.borderColor = stage.color + '44';
  dom.stageBadge.style.background = stage.color + '15';

  dom.currentStageName.textContent = `${stage.icon} ${stage.name}`;
  dom.currentStageName.style.color = stage.color;

  let remaining = 0;
  if (state.isInRest) {
    remaining = PK_REST_DURATION - state.restTimer;
    dom.stageTimeRemaining.textContent = `休息 ${formatShortTime(Math.max(0, remaining))}`;
    dom.stageTimeRemaining.style.color = '#ffd93d';
  } else {
    remaining = stage.duration - state.stageElapsed;
    dom.stageTimeRemaining.textContent = formatShortTime(Math.max(0, remaining));
    dom.stageTimeRemaining.style.color = stage.color;
  }

  let progress = 0;
  if (state.isInRest) {
    progress = (state.restTimer / PK_REST_DURATION) * 100;
    dom.progressFill.style.background = '#ffd93d';
  } else {
    progress = (state.stageElapsed / stage.duration) * 100;
    dom.progressFill.style.background = stage.color;
  }
  dom.progressFill.style.width = `${Math.min(100, progress)}%`;
  dom.progressFill.style.color = stage.color;

  dom.container.className = 'container';
  dom.container.classList.add(`bg-stage-${stage.id}`);

  updateTimeline();
  updateTips();
}

function updateTips() {
  const stage = STAGES[state.currentStageIndex];

  if (state.isInRest) {
    dom.stageTips.innerHTML = `
      <div class="tip-item highlight">☕ 休息时间 ${PK_REST_DURATION - state.restTimer}s</div>
      <div class="tip-item">💬 和粉丝聊聊天</div>
      <div class="tip-item">🙏 感谢大家的支持</div>
    `;
    return;
  }

  dom.stageTips.innerHTML = stage.tips.map((tip, i) => {
    const isHighlight = i === 0;
    return `<div class="tip-item ${isHighlight ? 'highlight' : ''}">${tip}</div>`;
  }).join('');
}

function getRemainingTotal() {
  return Math.max(0, state.totalSeconds);
}

function createConfetti() {
  const container = document.createElement('div');
  container.className = 'confetti-container';
  document.body.appendChild(container);

  const colors = ['#ff6b9d', '#c44dff', '#ffd93d', '#ff7675', '#74b9ff', '#ff6b6b', '#a29bfe'];
  for (let i = 0; i < 50; i++) {
    const confetti = document.createElement('div');
    confetti.className = 'confetti';
    confetti.style.left = Math.random() * 100 + '%';
    confetti.style.background = colors[Math.floor(Math.random() * colors.length)];
    confetti.style.width = (Math.random() * 8 + 4) + 'px';
    confetti.style.height = (Math.random() * 8 + 4) + 'px';
    confetti.style.borderRadius = Math.random() > 0.5 ? '50%' : '2px';
    confetti.style.animationDuration = (Math.random() * 2 + 2) + 's';
    confetti.style.animationDelay = (Math.random() * 0.5) + 's';
    container.appendChild(confetti);
  }

  setTimeout(() => container.remove(), 4000);
}

function switchToStage(index) {
  state.currentStageIndex = index;
  state.stageElapsed = 0;
  state.isInRest = false;
  state.restTimer = 0;
  state.hasTriggeredRest = false;

  if (index < STAGES.length) {
    const stage = STAGES[index];
    createConfetti();
    showNotification(
      `${stage.icon} ${stage.name}`,
      stage.tips[0],
      stage.icon
    );
    speak(stage.voiceText);
  }

  updateDisplay();
}

function handlePKStage() {
  if (state.isInRest) {
    state.restTimer++;
    if (state.restTimer >= PK_REST_DURATION) {
      state.isInRest = false;
      state.restTimer = 0;
      state.hasTriggeredRest = false;
      speak('休息结束，继续PK');
      showNotification('⚔️ PK继续！', '休息结束，继续战斗！', '⚔️');
    }
    updateDisplay();
    return;
  }

  if (state.stageElapsed > 0 &&
      state.stageElapsed % PK_REST_INTERVAL === 0 &&
      !state.hasTriggeredRest) {
    state.hasTriggeredRest = true;
    state.isInRest = true;
    state.restTimer = 0;
    speak('PK中间休息时间，感谢大家聊聊天');
    showNotification('☕ 休息时间', '感谢大家，聊聊天吧！', '☕');
  }

  if (state.stageElapsed > 0 && (state.stageElapsed - 1) % PK_REST_INTERVAL === 0 && state.hasTriggeredRest && !state.isInRest) {
    state.hasTriggeredRest = false;
  }

  updateDisplay();
}

function onTimerTick() {
  if (state.isPaused || state.isFinished) return;

  state.totalSeconds--;
  state.stageElapsed++;

  if (state.totalSeconds <= 0) {
    finishLivestream();
    return;
  }

  const stage = STAGES[state.currentStageIndex];

  if (!state.isInRest && state.stageElapsed >= stage.duration) {
    if (state.currentStageIndex < STAGES.length - 1) {
      switchToStage(state.currentStageIndex + 1);
    }
    updateDisplay();
    return;
  }

  if (stage.id === 3 || stage.id === 5) {
    handlePKStage();
    return;
  }

  updateDisplay();
}

function finishLivestream() {
  state.isFinished = true;
  state.isRunning = false;
  clearInterval(state.timerInterval);
  state.timerInterval = null;

  dom.startBtn.textContent = '🎉 直播结束！';
  dom.startBtn.classList.remove('running');
  dom.timerDisplay.textContent = '00:00:00';

  showNotification('🎉 直播结束！', '感谢大家的陪伴，下次见！', '🎉');
  speak('直播结束，感谢大家的支持，下次直播再见');

  dom.stageTips.innerHTML = `
    <div class="tip-item highlight">🙏 感谢所有粉丝的支持！</div>
    <div class="tip-item">📢 记得关注下一场直播预告</div>
    <div class="tip-item">💡 别忘了加粉丝群卡灯牌哦~</div>
  `;
}

// ========== 控制方法 ==========

function startLivestream() {
  if (state.isRunning) return;

  state.isRunning = true;
  state.isPaused = false;
  state.isFinished = false;
  state.currentStageIndex = 0;
  state.stageElapsed = 0;
  state.totalSeconds = 3 * 60 * 60;
  state.isInRest = false;
  state.restTimer = 0;
  state.hasTriggeredRest = false;

  dom.startBtn.textContent = '🟢 直播中...';
  dom.startBtn.classList.add('running');
  dom.pauseBtn.textContent = '⏸ 暂停';
  dom.pauseBtn.classList.remove('paused');

  const firstStage = STAGES[0];
  speak(firstStage.voiceText);
  showNotification(
    `${firstStage.icon} ${firstStage.name}`,
    '直播开始！加油！',
    firstStage.icon
  );

  updateDisplay();

  if (state.timerInterval) clearInterval(state.timerInterval);
  state.timerInterval = setInterval(onTimerTick, 1000);
}

function pauseLivestream() {
  if (!state.isRunning || state.isFinished) return;

  state.isPaused = !state.isPaused;

  if (state.isPaused) {
    dom.pauseBtn.textContent = '▶ 继续';
    dom.pauseBtn.classList.add('paused');
    showNotification('⏸ 已暂停', '点击"继续"继续直播', '⏸');
  } else {
    dom.pauseBtn.textContent = '⏸ 暂停';
    dom.pauseBtn.classList.remove('paused');
    showNotification('▶ 继续直播', '加油加油！', '▶');
  }
}

function resetLivestream() {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }

  state.isRunning = false;
  state.isPaused = false;
  state.isFinished = false;
  state.currentStageIndex = 0;
  state.stageElapsed = 0;
  state.totalSeconds = 3 * 60 * 60;
  state.isInRest = false;
  state.restTimer = 0;
  state.hasTriggeredRest = false;

  dom.startBtn.textContent = '▶ 开始直播';
  dom.startBtn.classList.remove('running');
  dom.pauseBtn.textContent = '⏸ 暂停';
  dom.pauseBtn.classList.remove('paused');
  dom.timerDisplay.textContent = '03:00:00';
  dom.timerDisplay.style.color = '#e84393';
  dom.container.className = 'container';
  dom.stageBadge.textContent = '引流阶段';
  dom.stageBadge.style.color = '#ff7675';
  dom.stageBadge.style.borderColor = 'rgba(255,255,255,0.2)';
  dom.stageBadge.style.background = 'rgba(255,255,255,0.1)';
  dom.currentStageName.textContent = '引流阶段';
  dom.currentStageName.style.color = '#ff7675';
  dom.progressFill.style.width = '0%';
  dom.progressFill.style.background = '#ff7675';
  dom.stageTimeRemaining.textContent = '00:00';

  dom.stageTips.innerHTML = `
    <div class="tip-item">💃 手势舞持续跳</div>
    <div class="tip-item">👍 关注点赞评论数据</div>
    <div class="tip-item">🔥 引导互动活跃气氛</div>
  `;

  updateTimeline();
  window.speechSynthesis.cancel();
}

function testNotification() {
  if (!state.isRunning) {
    showNotification('🔔 测试提醒', '语音提醒功能正常', '🔔');
    speak('这是测试语音提醒，语音功能正常');
  }
}

// ========== 事件绑定 ==========

dom.startBtn.addEventListener('click', () => {
  if (state.isFinished) {
    resetLivestream();
    setTimeout(() => startLivestream(), 300);
  } else {
    startLivestream();
  }
});

dom.pauseBtn.addEventListener('click', pauseLivestream);
dom.resetBtn.addEventListener('click', resetLivestream);
dom.testBtn.addEventListener('click', testNotification);

dom.voiceToggle.addEventListener('click', () => {
  state.voiceEnabled = !state.voiceEnabled;
  dom.voiceToggle.classList.toggle('active');
  dom.voiceToggle.textContent = state.voiceEnabled ? '🔊 语音提醒' : '🔇 已静音';
  if (state.voiceEnabled) {
    speak('语音提醒已开启');
  }
});

dom.fullscreenBtn.addEventListener('click', () => {
  if (!document.fullscreenElement) {
    document.documentElement.requestFullscreen();
  } else {
    document.exitFullscreen();
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === ' ' || e.key === 'Space') {
    e.preventDefault();
    if (state.isRunning) {
      pauseLivestream();
    } else {
      startLivestream();
    }
  }
  if (e.key === 'r' || e.key === 'R') {
    resetLivestream();
  }
  if (e.key === 'f' || e.key === 'F') {
    dom.fullscreenBtn.click();
  }
});

// ========== 初始化 ==========
initTimeline();
updateDisplay();

console.log('🎬 直播环节时钟已加载');
console.log('📋 功能说明:');
console.log('   - 空格键: 开始/暂停');
console.log('   - R键: 重置');
console.log('   - F键: 全屏');
console.log('   - 右下角: 语音开关');