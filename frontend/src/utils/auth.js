import axios from 'axios';

// Base API URL - change this if backend runs on different port
const API_BASE_URL = 'http://localhost:5000/api';
const API_ORIGINS = [API_BASE_URL, import.meta.env.VITE_API_URL]
  .filter(Boolean)
  .map((url) => new URL(url, window.location.origin).origin);

// Create axios instance with default config
const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json'
  }
});

/**
 * Store the login token issued by the backend
 * @param {Object} loginData - {token, expiresAt} where expiresAt is in Unix seconds
 */
export const storeAuthToken = ({ token, expiresAt }) => {
  localStorage.setItem('authToken', token);
  localStorage.setItem('authTokenExpiresAt', String(expiresAt));
};

/**
 * Get the login token
 * @returns {string|null} Token, or null if missing or expired
 */
const getAuthToken = () => {
  const expiresAt = Number(localStorage.getItem('authTokenExpiresAt'));
  return expiresAt * 1000 > Date.now() ? localStorage.getItem('authToken') : null;
};

const clearSession = () => {
  localStorage.removeItem('hostelUser');
  localStorage.removeItem('isAuthenticated');
  localStorage.removeItem('authToken');
  localStorage.removeItem('authTokenExpiresAt');
};

const persistAuthUser = (loginData) => {
  const userData = {
    userId: loginData.userId,
    name: loginData.name,
    role: loginData.role,
    staffId: loginData.staffId || null,
    rollNumber: loginData.rollNumber || null
  };
  storeAuthToken(loginData);
  localStorage.setItem('hostelUser', JSON.stringify(userData));
  localStorage.setItem('isAuthenticated', 'true');
};

/**
 * End the local session and return to the login page after the backend rejects
 * the login. Pages used without a login are left alone, and so is a login newer
 * than the rejected token (e.g. one replaced by a password change).
 */
const handleRejectedLogin = (rejectedToken) => {
  if (rejectedToken !== getAuthToken()) return;
  const hadSession = localStorage.getItem('isAuthenticated') === 'true';
  clearSession();
  if (hadSession) {
    window.location.replace('/login?expired=1');
  }
};

api.interceptors.request.use((config) => {
  const token = getAuthToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.data?.error?.code === 'AUTH_REQUIRED') {
      const sentHeader = error.config.headers.Authorization;
      handleRejectedLogin(sentHeader ? sentHeader.replace('Bearer ', '') : null);
    }
    return Promise.reject(error);
  }
);

/**
 * Wrap window.fetch so every direct fetch() to the backend carries the login
 * token and handles an expired login. Requests to other sites are untouched.
 */
export const installAuthenticatedFetch = () => {
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const url = new URL(input instanceof Request ? input.url : input, window.location.origin);
    if (!API_ORIGINS.includes(url.origin)) {
      return originalFetch(input, init);
    }

    const headers = new Headers(init.headers || (input instanceof Request ? input.headers : {}));
    const token = getAuthToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    const response = await originalFetch(input, { ...init, headers });
    if (response.status === 401) {
      const payload = await response.clone().json().catch(() => null);
      if (payload?.error?.code === 'AUTH_REQUIRED') {
        handleRejectedLogin(token);
      }
    }
    return response;
  };
};

// ===================================
// Authentication Functions
// ===================================

/**
 * Login user with email and password
 * @param {string} email - User email
 * @param {string} password - User password
 * @returns {Promise} Response with user data
 */
export const login = async (email, password, userType = 'student') => {
  try {
    const response = await api.post('/login', { email, password, userType });

    const payload = response.data || {};
    const loginData = payload.data || payload;

    if (payload.success) {
      persistAuthUser(loginData);
      return {
        success: true,
        ...loginData,
        message: payload.message
      };
    }
    return {
      success: false,
      message: payload.message || payload.error?.message || 'Login failed',
      error: payload.error || null
    };
  } catch (error) {
    if (error.response) {
      // Server responded with error
      const payload = error.response.data || {};
      return {
        success: false,
        message: payload.message || payload.error?.message || 'Login failed',
        error: payload.error || null
      };
    } else if (error.request) {
      // No response from server
      return {
        success: false,
        message: 'Cannot connect to server. Start backend on http://localhost:5000 and try again.'
      };
    } else {
      // Other errors
      return {
        success: false,
        message: 'An unexpected error occurred'
      };
    }
  }
};

/**
 * Logout user and clear session
 * 
 * 🔐 Security Features:
 * - Clears all session data from localStorage
 * - Attempts backend logout call (graceful degradation if fails)
 * - Ensures complete session invalidation
 * - Works correctly even if backend is unavailable
 * 
 * 🎯 Usage:
 * ```javascript
 * const handleLogout = async () => {
 *   await logout();
 *   navigate('/login', { replace: true });
 * };
 * ```
 * 
 * @returns {Promise<void>} Resolves when logout is complete
 */
export const logout = async () => {
  try {
    // Attempt to notify backend about logout
    await api.post('/logout');
  } catch (error) {
    // Backend logout failed - continue anyway
    console.warn('Backend logout failed (non-critical):', error.message);
  } finally {
    // CRITICAL: Always clear localStorage regardless of backend response
    // This ensures session is invalidated even if backend is down
    clearSession();
    
    // Optional: Clear any other app-specific data
    // localStorage.removeItem('appSettings');
    // sessionStorage.clear();
    
    console.log('✅ User logged out - session cleared');
  }
};

/**
 * Get current logged-in user from localStorage
 * @returns {Object|null} User object {userId, name, role} or null
 */
export const getCurrentUser = () => {
  const userStr = localStorage.getItem('hostelUser');
  if (userStr) {
    try {
      return JSON.parse(userStr);
    } catch (e) {
      return null;
    }
  }
  return null;
};

export const getAuthHeaders = (includeContentType = false) => {
  const token = getAuthToken();
  const headers = {};

  if (includeContentType) {
    headers['Content-Type'] = 'application/json';
  }

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  return headers;
};

/**
 * Check if user is authenticated
 * @returns {boolean} True if authenticated
 */
export const isAuthenticated = () => {
  return (
    localStorage.getItem('isAuthenticated') === 'true' &&
    getCurrentUser() !== null &&
    getAuthToken() !== null
  );
};

/**
 * Get user role
 * @returns {string|null} User role or null
 */
export const getUserRole = () => {
  const user = getCurrentUser();
  return user ? user.role : null;
};

/**
 * Download a file that needs a login (a plain link cannot send the token)
 * @param {string} url - Backend file URL
 */
export const downloadProtectedFile = async (url) => {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error('Unable to download file');
  }
  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = url.split('/').pop();
  link.click();
  URL.revokeObjectURL(objectUrl);
};

/**
 * Test backend connection
 * @returns {Promise} Test response
 */
export const testConnection = async () => {
  try {
    const response = await api.get('/test');
    return response.data;
  } catch (error) {
    return {
      success: false,
      message: 'Backend connection failed'
    };
  }
};

// ===================================
// Route Guards / Authorization
// ===================================

/**
 * Check if user has required role
 * @param {string} requiredRole - Required role to access resource
 * @returns {boolean} True if user has required role
 */
export const hasRole = (requiredRole) => {
  const userRole = getUserRole();
  return userRole === requiredRole;
};

/**
 * Check if user has any of the required roles
 * @param {Array} requiredRoles - Array of allowed roles
 * @returns {boolean} True if user has any of the required roles
 */
export const hasAnyRole = (requiredRoles) => {
  const userRole = getUserRole();
  return requiredRoles.includes(userRole);
};

/**
 * Get dashboard path based on user role
 * @returns {string} Dashboard path
 */
export const getDashboardPath = () => {
  const role = getUserRole();
  switch (role) {
    case 'student':
      return '/student/dashboard';
    case 'warden':
      return '/warden/dashboard';
    case 'admin':
      return '/admin/dashboard';
    case 'technician':
      return '/technician/dashboard';
    case 'security':
      return '/security/dashboard';
    default:
      return '/login';
  }
};

export default api;
