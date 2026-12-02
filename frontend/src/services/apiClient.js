import axios from "axios";

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1",
});

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let refreshPromise = null;

async function refreshAccessToken() {
  const refreshToken = localStorage.getItem("refresh_token");
  if (!refreshToken) throw new Error("No refresh token available");

  const { data } = await axios.post(`${apiClient.defaults.baseURL}/auth/refresh`, {
    refresh_token: refreshToken,
  });
  localStorage.setItem("access_token", data.access_token);
  localStorage.setItem("refresh_token", data.refresh_token);
  return data.access_token;
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { config, response } = error;
    // Two-step sign-in must be set up first: the app shows the setup screen.
    if (response?.status === 403 && response.data?.error_code === "MFA_SETUP_REQUIRED") {
      window.dispatchEvent(new Event("ygt:mfa-setup"));
    }
    // A wrong sign-in code is a 401 too, but not an expired session.
    if (response?.status === 401 && !config._retried && !/^\/auth\/(login|register|refresh|logout|invite|mfa)(?:[/?]|$)/.test(config.url)) {
      config._retried = true;
      try {
        refreshPromise ??= refreshAccessToken().finally(() => {
          refreshPromise = null;
        });
        const newToken = await refreshPromise;
        config.headers.Authorization = `Bearer ${newToken}`;
        return apiClient(config);
      } catch (refreshError) {
        // Temporary connectivity or server failures must not end a session.
        if (![401, 403].includes(refreshError.response?.status)) {
          return Promise.reject(refreshError);
        }
        localStorage.removeItem("access_token");
        localStorage.removeItem("refresh_token");
        window.location.assign("/login");
      }
    }
    return Promise.reject(error);
  }
);

export default apiClient;
