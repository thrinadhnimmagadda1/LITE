// API configuration
export const API_BASE_URL = process.env.REACT_APP_API_URL || '/api';

export const API_ENDPOINTS = {
  PAPERS: `${API_BASE_URL}/papers/`,
  PAPERS_ALL_CLUSTERING: `${API_BASE_URL}/papers/all-for-clustering/`,
  // Add other API endpoints here
};
