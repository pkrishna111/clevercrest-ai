import { ThemeProvider } from './app/theme/ThemeProvider'
import { AuthProvider } from './app/auth/AuthProvider'
import { RouterProvider } from './app/router/RouterProvider'
import { ToastProvider } from './components/ui/ToastProvider'

function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider />
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}

export default App
