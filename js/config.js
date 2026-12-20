window.APP_CONFIG = {
  version: "v5.6 • Question Bank & TRE Ready",
  whatsappNumber: "",
  announcements: [
    { tag: "NEW", text: "Strict Commission & Subject-wise filtering is live — zero cross-exam mixing!" },
    { tag: "NEW", text: "BPSC PYQ Question Bank & BPSC TRE (1.0, 2.0, 3.0) auto-tagging enabled!" },
    { tag: "PRO", text: "Switch between EN & हिंदी anytime during tests or solutions." }
  ],
  subjects: [
    { id: "History", name: "History", icon: "🏛️", bg: "rgba(245,158,11,0.15)", color: "#f59e0b" },
    { id: "Polity", name: "Polity", icon: "⚖️", bg: "rgba(59,130,246,0.15)", color: "#3b82f6" },
    { id: "Science", name: "Science", icon: "🧬", bg: "rgba(16,185,129,0.15)", color: "#10b981" },
    { id: "Geography", name: "Geography", icon: "🌍", bg: "rgba(139,92,246,0.15)", color: "#8b5cf6" },
    { id: "Economy", name: "Economy", icon: "💰", bg: "rgba(234,179,8,0.15)", color: "#eab308" },
    { id: "Current Affairs", name: "Current Affairs", icon: "📰", bg: "rgba(6,182,212,0.15)", color: "#06b6d4" },
    { id: "English Language", name: "English Language", icon: "🔤", bg: "rgba(236,72,153,0.15)", color: "#ec4899" },
    { id: "Hindi Language", name: "Hindi Language", icon: "📖", bg: "rgba(239,68,68,0.15)", color: "#ef4444" }
  ],
  boards: [
    {
      id: "SSC",
      name: "SSC EXAMS",
      sub: "CGL, CHSL (+2 / -0.50 Pattern)",
      icon: "🏛️",
      badge: "NEW",
      badgeType: "new",
      exams: [
        {
          id: "SSC CGL",
          name: "SSC CGL",
          sub: "Combined Graduate Level",
          icon: "🎓",
          stages: ["Tier-1", "Tier-2"],
          matchExams: ["SSC CGL"]
        },
        {
          id: "SSC CHSL",
          name: "SSC CHSL",
          sub: "10+2 LDC & DEO",
          icon: "📝",
          stages: ["Tier-1", "Tier-2"],
          matchExams: ["SSC CHSL"]
        }
      ]
    },
    {
      id: "RRB",
      name: "RAILWAY EXAMS (RRB)",
      sub: "NTPC, Group D (+1 / -0.33 Pattern)",
      icon: "🚆",
      badge: "NEW",
      badgeType: "new",
      exams: [
        {
          id: "RRB NTPC",
          name: "RRB NTPC",
          sub: "Graduate & Undergraduate",
          icon: "🚄",
          stages: ["CBT-1", "CBT-2"],
          matchExams: ["RRB NTPC"]
        },
        {
          id: "RRB Group D",
          name: "RRB Group D",
          sub: "Level-1 Posts",
          icon: "⚙️",
          stages: ["CBT-1"],
          matchExams: ["RRB Group D"]
        }
      ]
    },
    {
      id: "BPSC",
      name: "BIHAR STATE EXAMS",
      sub: "BPSC, BSSC & BPSC TRE (Teacher)",
      icon: "📜",
      badge: "NEW",
      badgeType: "new",
      exams: [
        {
          id: "BPSC",
          name: "BPSC",
          sub: "Combined, CDPO, BAO, ASO, AEDO & Commission Exams",
          icon: "🏛️",
          stages: [],
          matchExams: ["BPSC", "BPSC ASO", "BPSC AEDO", "CDPO", "BAO"],
          excludeExams: ["TRE", "Teacher", "Headmaster"]
        },
        {
          id: "BSSC",
          name: "BSSC",
          sub: "Bihar Staff Selection Commission",
          icon: "📚",
          stages: [],
          matchExams: ["BSSC"]
        },
        {
          id: "BPSC TRE",
          name: "BPSC TRE",
          sub: "Teacher Recruitment (TRE 1.0, 2.0, 3.0 & 4.0)",
          icon: "👨‍🏫",
          stages: [],
          matchExams: ["BPSC TRE", "Teacher", "Headmaster"]
        }
      ]
    },
    {
      id: "DEFENCE",
      name: "DEFENCE & IB",
      sub: "IB ACIO, CDS, AFCAT",
      icon: "🛡️",
      badge: "COMING SOON",
      badgeType: "soon",
      comingSoon: true,
      exams: []
    }
  ]
};
