import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export const api = axios.create({ baseURL: API_BASE });

export const getFailures = (params) => api.get('/failures', { params });
export const getFailure = (id) => api.get(`/failures/${id}`);
export const getCategoryStats = () => api.get('/failures/stats/categories');
export const getCostStats = () => api.get('/failures/stats/cost');
export const getHealth = () => api.get('/health');
