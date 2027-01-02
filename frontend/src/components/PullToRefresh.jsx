import React, { useCallback, useEffect, useRef, useState } from 'react';

const DEFAULT_THRESHOLD = 64;
const MAX_PULL = 110;
const REFRESHING_HEIGHT = 48;
const DRAG_DEADZONE = 6;

function isTargetAtTop(target, container) {
  let node = target;
  while (node && node !== container) {
    if (node.scrollTop > 0) {
      return false;
    }
    node = node.parentElement;
  }
  return !container || container.scrollTop <= 0;
}

function PullToRefresh({
  onRefresh,
  refreshing = false,
  disabled = false,
  threshold = DEFAULT_THRESHOLD,
  children,
}) {
  const containerRef = useRef(null);
  const startYRef = useRef(0);
  const startXRef = useRef(0);
  const canPullRef = useRef(false);
  const pullingRef = useRef(false);
  const pullDistanceRef = useRef(0);

  const [pullDistance, setPullDistance] = useState(0);
  const [isDragging, setIsDragging] = useState(false);

  const resetPull = useCallback(() => {
    canPullRef.current = false;
    pullingRef.current = false;
    pullDistanceRef.current = 0;
    setPullDistance(0);
    setIsDragging(false);
  }, []);

  const handleTouchStart = useCallback(
    (e) => {
      if (disabled || refreshing || e.touches.length !== 1) {
        canPullRef.current = false;
        return;
      }

      const container = containerRef.current;
      if (!isTargetAtTop(e.target, container)) {
        canPullRef.current = false;
        return;
      }

      startYRef.current = e.touches[0].clientY;
      startXRef.current = e.touches[0].clientX;
      canPullRef.current = true;
      pullingRef.current = false;
    },
    [disabled, refreshing]
  );

  const handleTouchEnd = useCallback(() => {
    if (!canPullRef.current && !pullingRef.current) {
      return;
    }

    const finalDistance = pullDistanceRef.current;
    const shouldRefresh =
      pullingRef.current && finalDistance >= threshold && !disabled && !refreshing;

    resetPull();

    if (shouldRefresh && typeof onRefresh === 'function') {
      onRefresh();
    }
  }, [disabled, onRefresh, refreshing, resetPull, threshold]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    const handleTouchMove = (e) => {
      if (!canPullRef.current || disabled || refreshing || e.touches.length !== 1) {
        return;
      }

      const currentY = e.touches[0].clientY;
      const currentX = e.touches[0].clientX;
      const deltaY = currentY - startYRef.current;
      const deltaX = currentX - startXRef.current;

      if (!pullingRef.current) {
        // Ignore upward swipes or primarily horizontal gestures (e.g. scrolling code blocks)
        if (deltaY <= DRAG_DEADZONE || Math.abs(deltaX) > Math.abs(deltaY)) {
          if (deltaY < -DRAG_DEADZONE || Math.abs(deltaX) > Math.abs(deltaY) + DRAG_DEADZONE) {
            canPullRef.current = false;
          }
          return;
        }
        pullingRef.current = true;
        setIsDragging(true);
      }

      if (deltaY <= 0) {
        pullDistanceRef.current = 0;
        setPullDistance(0);
        return;
      }

      if (e.cancelable) {
        e.preventDefault();
      }

      const damped = Math.min(MAX_PULL, Math.round(deltaY * 0.5));
      pullDistanceRef.current = damped;
      setPullDistance(damped);
    };

    container.addEventListener('touchmove', handleTouchMove, { passive: false });
    return () => {
      container.removeEventListener('touchmove', handleTouchMove);
    };
  }, [disabled, refreshing]);

  const isReady = pullDistance >= threshold;
  const indicatorHeight = refreshing ? REFRESHING_HEIGHT : pullDistance;
  const progress = Math.min(1, pullDistance / threshold);

  let statusText = '';
  if (refreshing) {
    statusText = 'Refreshing results...';
  } else if (isReady) {
    statusText = 'Release to refresh';
  } else if (pullDistance > 0) {
    statusText = 'Pull down to refresh';
  }

  return (
    <div
      ref={containerRef}
      className={`ptr-container ${isDragging ? 'ptr-dragging' : ''} ${
        refreshing ? 'ptr-refreshing' : ''
      }`}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={handleTouchEnd}
    >
      <div
        className="ptr-indicator"
        style={{
          height: `${indicatorHeight}px`,
          opacity: refreshing ? 1 : progress,
        }}
        role={statusText ? 'status' : undefined}
        aria-live="polite"
      >
        <div className="ptr-indicator-content">
          {refreshing ? (
            <span className="ptr-spinner" aria-hidden="true" />
          ) : (
            <svg
              className={`ptr-arrow ${isReady ? 'ptr-arrow-ready' : ''}`}
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <line x1="12" y1="5" x2="12" y2="19" />
              <polyline points="19 12 12 19 5 12" />
            </svg>
          )}
          <span className="ptr-text">{statusText}</span>
        </div>
      </div>

      <div className="ptr-mobile-hint" aria-hidden="true">
        Pull down to refresh
      </div>

      <div className="ptr-content">{children}</div>
    </div>
  );
}

export default PullToRefresh;
