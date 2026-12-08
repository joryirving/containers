package main

import (
	"testing"
	"time"

	"github.com/joryirving/containers/testhelpers"
	"github.com/stretchr/testify/require"
	"github.com/testcontainers/testcontainers-go"
	"github.com/testcontainers/testcontainers-go/wait"
)

func Test(t *testing.T) {
	image := testhelpers.GetTestImage("ghcr.io/joryirving/orca:rolling")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/orca-server/bin/orca-ide", "--version")
	testhelpers.TestCommandSucceeds(t, image, nil, "/usr/local/bin/opencode", "--version")
	testhelpers.TestCommandSucceeds(t, image, nil, "/usr/bin/git", "--version")
	testhelpers.TestCommandSucceeds(t, image, nil, "/usr/bin/rg", "--version")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/mise/shims/kubectl", "version", "--client")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/mise/shims/flux", "version", "--client")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/mise/shims/sops", "--version")
}

func TestHeadlessServer(t *testing.T) {
	image := testhelpers.GetTestImage("ghcr.io/joryirving/orca:rolling")
	container, err := testcontainers.Run(t.Context(), image,
		testcontainers.WithExposedPorts("6768/tcp"),
		testcontainers.WithWaitStrategy(wait.ForListeningPort("6768/tcp").WithStartupTimeout(90*time.Second)),
	)
	testcontainers.CleanupContainer(t, container)
	require.NoError(t, err)
	testhelpers.TestExecSucceeds(t, container, "/opt/orca-server/bin/orca-ide", "status", "--json")
}
