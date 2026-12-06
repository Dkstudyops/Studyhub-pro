window.APP_CONFIG = {
  version: "v5.0 • Faceted Architecture",
  whatsappNumber: "",
  announcements: [
    { tag: "NEW", text: "Multi-dimensional Exam Explorer (Board → Exam → Tier → Subject) is live!" },
    { tag: "PRO", text: "Switch between EN & हिंदी anytime during tests or solutions." },
    { tag: "NEW", text: "BPSC TRE 3.0 English & Hindi Language questions added!" }
  ],
  subjects: [
    { id: "History", name: "History", icon: "🏛️", bg: "rgba(245,158,11,0.15)", color: "#f59e0b" },
    { id: "Polity", name: "Polity", icon: "⚖️", bg: "rgba(59,130,246,0.15)", color: "#3b82f6" },
    { id: "Science", name: "Science", icon: "🧬", bg: "rgba(16,185,129,0.15)", color: "#10b981" },
    { id: "Physics", name: "Science: Physics", icon: "⚛️", bg: "rgba(59,130,246,0.15)", color: "#3b82f6" },
    { id: "Chemistry", name: "Science: Chemistry", icon: "🧪", bg: "rgba(239,68,68,0.15)", color: "#ef4444" },
    { id: "Biology", name: "Science: Biology", icon: "🌿", bg: "rgba(34,197,94,0.15)", color: "#22c55e" },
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
      sub: "CGL, CHSL, MTS (+2 / -0.50 Pattern)",
      icon: "🏛️",
      badge: "NEW",
      badgeType: "new",
      exams: [
        { id: "SSC CGL", name: "SSC CGL", sub: "Combined Graduate Level", icon: "🎓", stages: ["Tier-1", "Tier-2"] },
        { id: "SSC CHSL", name: "SSC CHSL", sub: "10+2 LDC & DEO", icon: "📝", stages: ["Tier-1", "Tier-2"] }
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
        { id: "RRB NTPC", name: "RRB NTPC", sub: "Graduate & Undergraduate", icon: "🚄", stages: ["CBT-1", "CBT-2"] },
        { id: "RRB Group D", name: "RRB Group D", sub: "Level-1 Posts", icon: "⚙️", stages: ["CBT-1"] }
      ]
    },
    {
      id: "BPSC",
      name: "BIHAR STATE EXAMS",
      sub: "BPSC Prelims, BSSC Inter-Level, BPSC TRE",
      icon: "📜",
      badge: "NEW",
      badgeType: "new",
      exams: [
        { id: "BPSC", name: "BPSC Combined", sub: "Civil Services Prelims", icon: "🏛️", stages: ["Prelims"] },
        { id: "BSSC", name: "BSSC Inter-Level", sub: "2nd Inter-Level Exam", icon: "📚", stages: ["Prelims", "Mains"] },
        { id: "BPSC TRE 3.0", name: "BPSC TRE 3.0", sub: "Teacher Recruitment (Class 11-12)", icon: "👨‍🏫", stages: ["Written Exam"] }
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
