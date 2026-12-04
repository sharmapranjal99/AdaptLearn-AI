import { Navigate, Route, Routes } from 'react-router-dom'
import { Loading } from './components/ui'
import { homeFor, useAuth } from './context/AuthContext'
import AppLayout from './layouts/AppLayout'
import AdminAIUsage from './pages/admin/AIUsage'
import AdminDashboard from './pages/admin/Dashboard'
import AdminUsers from './pages/admin/Users'
import Login from './pages/auth/Login'
import Register from './pages/auth/Register'
import StudentActivities from './pages/student/Activities'
import StudentAssessment from './pages/student/Assessment'
import StudentAssignments from './pages/student/Assignments'
import StudentDashboard from './pages/student/Dashboard'
import StudentConversation from './pages/student/Conversation'
import StudentFeedback from './pages/student/Feedback'
import GetStarted from './pages/student/GetStarted'
import StudentLearn from './pages/student/Learn'
import StudentProfile from './pages/student/Profile'
import StudentProgress from './pages/student/Progress'
import StudentRoadmap from './pages/student/Roadmap'
import StudentSubjects from './pages/student/Subjects'
import TeacherAssignments from './pages/teacher/Assignments'
import TeacherDashboard from './pages/teacher/Dashboard'
import TeacherDocuments from './pages/teacher/Documents'
import TeacherFeedback from './pages/teacher/SentFeedback'
import RLInsights from './pages/teacher/RLInsights'
import TeacherStudentDetail from './pages/teacher/StudentDetail'
import TeacherStudents from './pages/teacher/Students'
import TeacherSubjects from './pages/teacher/Subjects'

function Protected({ role, children }) {
  const { user, loading } = useAuth()
  if (loading) return <Loading />
  if (!user) return <Navigate to="/login" replace />
  if (role && user.role !== role) return <Navigate to={homeFor(user.role)} replace />
  return children
}

function Home() {
  const { user, loading } = useAuth()
  if (loading) return <Loading />
  return <Navigate to={user ? homeFor(user.role) : '/login'} replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />

      <Route path="/student" element={<Protected role="student"><AppLayout /></Protected>}>
        <Route index element={<StudentDashboard />} />
        <Route path="subjects" element={<StudentSubjects />} />
        <Route path="start" element={<GetStarted />} />
        <Route path="conversation" element={<StudentConversation />} />
        <Route path="conversation/:id" element={<StudentConversation />} />
        <Route path="assessment" element={<StudentAssessment />} />
        <Route path="assessment/:id" element={<StudentAssessment />} />
        <Route path="profile" element={<StudentProfile />} />
        <Route path="roadmap" element={<StudentRoadmap />} />
        <Route path="activities" element={<StudentActivities />} />
        <Route path="activities/:id" element={<StudentActivities />} />
        <Route path="learn" element={<StudentLearn />} />
        <Route path="assignments" element={<StudentAssignments />} />
        <Route path="assignments/:id" element={<StudentAssignments />} />
        <Route path="progress" element={<StudentProgress />} />
        <Route path="feedback" element={<StudentFeedback />} />
      </Route>

      <Route path="/teacher" element={<Protected role="teacher"><AppLayout /></Protected>}>
        <Route index element={<TeacherDashboard />} />
        <Route path="subjects" element={<TeacherSubjects />} />
        <Route path="documents" element={<TeacherDocuments />} />
        <Route path="students" element={<TeacherStudents />} />
        <Route path="students/:id" element={<TeacherStudentDetail />} />
        <Route path="assignments" element={<TeacherAssignments />} />
        <Route path="assignments/:id" element={<TeacherAssignments />} />
        <Route path="rl" element={<RLInsights />} />
        <Route path="feedback" element={<TeacherFeedback />} />
      </Route>

      <Route path="/admin" element={<Protected role="admin"><AppLayout /></Protected>}>
        <Route index element={<AdminDashboard />} />
        <Route path="users" element={<AdminUsers />} />
        <Route path="subjects" element={<TeacherSubjects />} />
        <Route path="documents" element={<TeacherDocuments />} />
        <Route path="ai-usage" element={<AdminAIUsage />} />
        <Route path="rl" element={<RLInsights />} />
        <Route path="students/:id" element={<TeacherStudentDetail />} />
      </Route>

      <Route path="*" element={<Home />} />
    </Routes>
  )
}
