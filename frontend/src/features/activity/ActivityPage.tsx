import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../../services/apiClient";
import {
  getRecentActivity,
  type AgentEvent,
} from "../../services/activityService";

import ActivityTimeline from "./ActivityTimeline";
import ResearchDashboard from "./ResearchDashboard";

import "../../styles/activity.css";

const PAGE_SIZE = 50;

type ActivityTab = "activity" | "research";

export default function ActivityPage() {
  const [activeTab, setActiveTab] = useState<ActivityTab>("activity");

  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [total, setTotal] = useState(0);

  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);

  const [error, setError] = useState<string | null>(null);

  const loadInitialActivity = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const response = await getRecentActivity(PAGE_SIZE, 0);

      setEvents(response.events);
      setTotal(response.total);
    } catch (error) {
      setError(
        error instanceof ApiError
          ? error.message
          : "Unable to load activity.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadMoreActivity = async () => {
    if (loadingMore || loading || events.length >= total) {
      return;
    }

    setLoadingMore(true);
    setError(null);

    try {
      const response = await getRecentActivity(
        PAGE_SIZE,
        events.length,
      );

      setEvents((previous) => [
        ...previous,
        ...response.events,
      ]);

      setTotal(response.total);
    } catch (error) {
      setError(
        error instanceof ApiError
          ? error.message
          : "Unable to load more activity.",
      );
    } finally {
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    void loadInitialActivity();
  }, [loadInitialActivity]);

  const hasMore = events.length < total;

  return (
    <section className="activity-page">
      <header className="activity-header">
        <div>
          <h1>Activity</h1>
          <p>
            Monitor agent execution and research performance.
          </p>
        </div>

        {activeTab === "activity" && (
          <button
            className="activity-refresh-button"
            onClick={() => void loadInitialActivity()}
            disabled={loading}
          >
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        )}
      </header>

      <div
        className="activity-tabs"
        role="tablist"
        aria-label="Activity views"
      >
        <button
          id="activity-tab"
          type="button"
          role="tab"
          aria-selected={activeTab === "activity"}
          aria-controls="activity-panel"
          className={`activity-tab ${
            activeTab === "activity" ? "activity-tab--active" : ""
          }`}
          onClick={() => setActiveTab("activity")}
        >
          Activity
        </button>

        <button
          id="research-tab"
          type="button"
          role="tab"
          aria-selected={activeTab === "research"}
          aria-controls="research-panel"
          className={`activity-tab ${
            activeTab === "research" ? "activity-tab--active" : ""
          }`}
          onClick={() => setActiveTab("research")}
        >
          Research Dashboard
        </button>
      </div>

      {activeTab === "activity" ? (
        <div
          id="activity-panel"
          role="tabpanel"
          aria-labelledby="activity-tab"
        >
          <div className="activity-summary">
            <div className="activity-summary-card">
              <span className="activity-summary-label">
                Recorded events
              </span>
              <strong>{total}</strong>
            </div>

            <div className="activity-summary-card">
              <span className="activity-summary-label">
                Displayed events
              </span>
              <strong>{events.length}</strong>
            </div>
          </div>

          {error && (
            <div className="activity-error" role="alert">
              <span>{error}</span>
              <button
                onClick={() => void loadInitialActivity()}
                disabled={loading}
              >
                Try again
              </button>
            </div>
          )}

          {loading ? (
            <div className="activity-loading">
              Loading activity...
            </div>
          ) : error && events.length === 0 ? null : (
            <>
              <ActivityTimeline events={events} />

              {hasMore && (
                <div className="activity-load-more">
                  <button
                    onClick={() => void loadMoreActivity()}
                    disabled={loadingMore || loading}
                  >
                    {loadingMore ? "Loading..." : "Load more"}
                  </button>
                </div>
              )}

              {!hasMore && events.length > 0 && (
                <p className="activity-end-message">
                  You've reached the end of your activity.
                </p>
              )}
            </>
          )}
        </div>
      ) : (
        <div
          id="research-panel"
          role="tabpanel"
          aria-labelledby="research-tab"
        >
          <ResearchDashboard />
        </div>
      )}
    </section>
  );
}